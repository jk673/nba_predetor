"""
Betman Proto client: paced requests, raw response cache and block detection.

Betman drops connections when requests come too quickly (about 20 requests in a
few minutes was enough), so requests are spaced 20 seconds apart by default and
every closed round is cached on disk and never requested again. Only pages
that are visible without logging in are requested. See
docs/data_sources/betman.md.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import tempfile
import time
import zlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

logger = logging.getLogger(__name__)

BASE_URL = "https://www.betman.co.kr"
ROUND_LIST_URL = f"{BASE_URL}/buyPsblGame/inqCacheBuyAbleGameInfoList.do"
ROUND_DETAIL_URL = f"{BASE_URL}/buyPsblGame/gameInfoInq.do"
PROTO_GAME_ID = "G101"  # 프로토 승부식
DEFAULT_CACHE_DIR = Path("data/raw/betman/rounds")
# Time of the last request, shared by every script so that two of them running
# at once (a backfill and the evening collection) still keep one common pace.
DEFAULT_PACE_FILE = Path("data/raw/betman/.last_request")
DEFAULT_INTERVAL_SECONDS = 20.0

# A round is treated as final (no more result or odds updates) this long after its sale ends.
FINAL_AFTER = timedelta(hours=72)

_SUBMIT_INFO = {"_sbmInfo": {"debugMode": "false"}}
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)


class BetmanBlockedError(Exception):
    """Betman did not answer normally: connection dropped, error page or error status."""


def round_year(gm_ts: int) -> int:
    """Calendar year of a round number (gmTs is YY0NNN)."""
    return 2000 + gm_ts // 10000


def has_rows(payload: dict[str, Any]) -> bool:
    """True if the round response lists any game."""
    return bool((payload.get("compSchedules") or {}).get("datas"))


def is_missing_round(payload: dict[str, Any]) -> bool:
    """True if the response has the shape Betman gives for a round number that does not exist."""
    return payload.get("compSchedules") is None and payload.get("currentLottery") is None


class SharedPacer:
    """
    Keeps a minimum interval between requests across processes.

    The time of the last request is kept in a small file, so that separate
    scripts running at the same time share one pace instead of each keeping
    its own.
    """

    def __init__(
        self,
        path: Path,
        interval_seconds: float,
        time_func: Callable[[], float] | None = None,
        sleep_func: Callable[[float], None] | None = None,
    ):
        self.path = Path(path)
        self.interval_seconds = interval_seconds
        self.time_func = time_func or time.time
        self.sleep_func = sleep_func or time.sleep

    def _last_request(self) -> float | None:
        try:
            return float(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def wait(self) -> float:
        """Sleep until the interval since the last request (by anyone) has passed."""
        waited = 0.0
        last = self._last_request()
        if last is not None:
            elapsed = self.time_func() - last
            if 0 <= elapsed < self.interval_seconds:
                waited = self.interval_seconds - elapsed
                self.sleep_func(waited)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(repr(self.time_func()), encoding="utf-8")
        return waited


class BetmanClient:
    """Fetches Proto round data from Betman."""

    def __init__(
        self,
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        rate_limiter: RateLimiter | SharedPacer | None = None,
        retry_delay: float = 0.0,
        pace_file: Path | None = None,
    ):
        """
        Args:
            cache_dir: Directory for raw responses; None disables caching
            interval_seconds: Minimum seconds between network requests
            timeout: Per-request timeout in seconds
            session: HTTP session (injectable for tests)
            rate_limiter: Custom rate limiter (injectable for tests)
            retry_delay: Extra seconds before the one retry of a failed request
                (every attempt already waits for the request interval)
            pace_file: File that shares the request pace with other processes;
                None paces this process only
        """
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.timeout = timeout
        self.session = session or requests.Session()
        if rate_limiter is not None:
            self.rate_limiter = rate_limiter
        elif pace_file is not None:
            self.rate_limiter = SharedPacer(pace_file, interval_seconds)
        else:
            self.rate_limiter = RateLimiter(interval_seconds=interval_seconds)
        self.retry_delay = retry_delay

    # --- cache -----------------------------------------------------------------

    def _cache_path(self, gm_ts: int) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / f"{gm_ts}.json.gz"

    def is_cached(self, gm_ts: int) -> bool:
        """True if this round is stored on disk and will not be requested again."""
        path = self._cache_path(gm_ts)
        return path is not None and path.exists()

    def _read_cache(self, path: Path) -> dict[str, Any] | None:
        """Read a cached response; a damaged file is removed so the round is fetched again."""
        try:
            return json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
        except (OSError, EOFError, ValueError, zlib.error) as e:
            logger.warning(f"Cache file {path} is damaged ({type(e).__name__}); fetching again")
            path.unlink(missing_ok=True)
            return None

    def _write_cache(self, path: Path, payload: dict[str, Any]) -> None:
        """Write through a temporary file so an interrupted run never leaves half a file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        data = gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    @staticmethod
    def _is_final(gm_ts: int, payload: dict[str, Any], now: datetime) -> bool:
        """Whether the response can no longer change and is safe to cache."""
        if not has_rows(payload):
            # A missing round number of an earlier year stays missing; one of this
            # year may simply not have been opened yet. Any other empty answer
            # (maintenance, a soft block) is never cached.
            return is_missing_round(payload) and round_year(gm_ts) < now.year
        sale_end = (payload.get("currentLottery") or {}).get("saleEndDate")
        if sale_end is None:
            return False
        return datetime.fromtimestamp(sale_end / 1000, tz=UTC) + FINAL_AFTER <= now

    # --- network ---------------------------------------------------------------

    def _headers(self, referer: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": BASE_URL,
            "Referer": referer,
            "User-Agent": _USER_AGENT,
        }

    def _post_once(self, url: str, body: dict[str, Any], referer: str) -> dict[str, Any]:
        # Every attempt, retries included, waits for the request interval.
        self.rate_limiter.wait()
        response = self.session.post(
            url, json=body, headers=self._headers(referer), timeout=self.timeout
        )
        response.raise_for_status()
        return response.json()

    def _post(self, url: str, body: dict[str, Any], referer: str) -> dict[str, Any]:
        try:
            payload = retry_with_backoff(
                self._post_once,
                args=(url, body, referer),
                max_retries=1,
                initial_delay=self.retry_delay,
                logger=logger,
            )
        except (requests.exceptions.RequestException, OSError, ValueError) as e:
            raise BetmanBlockedError(f"{type(e).__name__}: {e}") from e
        status = (
            (payload.get("rsMsg") or {}).get("statusCode") if isinstance(payload, dict) else None
        )
        if status != "S":
            raise BetmanBlockedError(f"unexpected response status: {status!r}")
        return payload

    def list_open_rounds(self) -> list[int]:
        """Round numbers (gmTs) of the Proto 승부식 rounds currently on sale."""
        payload = self._post(
            ROUND_LIST_URL,
            {"_sbmInfo": _SUBMIT_INFO},
            f"{BASE_URL}/main/mainPage/gamebuy/buyableGameList.do",
        )
        return [
            int(game["gmTs"])
            for game in payload.get("protoGames") or []
            if game.get("gmId") == PROTO_GAME_ID
        ]

    def get_round(
        self, gm_ts: int, now: datetime | None = None, use_cache: bool = True
    ) -> dict[str, Any]:
        """
        Return the raw response for one round.

        A cached response is used when present. A response is cached once the
        round is final: 72 hours after its sale ended, or, for a round number
        that does not exist, once its year is over.

        Args:
            gm_ts: Round number, YY0NNN
            now: Override for the current time (for tests)
            use_cache: False to always request, e.g. to refresh results

        Raises:
            BetmanBlockedError: Betman did not answer normally
        """
        path = self._cache_path(gm_ts)
        if use_cache and path is not None and path.exists():
            cached = self._read_cache(path)
            if cached is not None:
                return cached

        payload = self._post(
            ROUND_DETAIL_URL,
            {"gmId": PROTO_GAME_ID, "gmTs": gm_ts, "gameYear": "", "_sbmInfo": _SUBMIT_INFO},
            f"{BASE_URL}/main/mainPage/gamebuy/gameSlip.do?gmId={PROTO_GAME_ID}&gmTs={gm_ts}",
        )

        now = now or datetime.now(UTC)
        if path is not None and self._is_final(gm_ts, payload, now):
            self._write_cache(path, payload)
        return payload

"""
Rate limiter utility for API calls.

Enforces minimum interval between calls to respect API rate limits.
"""

import time
import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class RateLimiter:
    """
    Rate limiter that enforces minimum interval between API calls.

    Default interval: 360 seconds (6 minutes) to stay within
    ~10 calls/hour rate limit for StatPal API.

    Usage:
        limiter = RateLimiter(interval_seconds=360)
        for team in teams:
            # Does nothing before first call, sleeps before subsequent calls
            limiter.wait()
            fetch_roster(team)
    """

    def __init__(
        self,
        interval_seconds: float = 360.0,
        sleep_func: Optional[Callable[[float], None]] = None,
    ):
        """
        Initialize rate limiter.

        Args:
            interval_seconds: Minimum seconds between calls (default 360 = 6 minutes)
            sleep_func: Custom sleep function (for testing). Defaults to time.sleep.
        """
        self.interval_seconds = interval_seconds
        self.sleep_func = sleep_func or time.sleep
        self._last_call_time: Optional[float] = None
        self._call_count: int = 0

    def wait(self) -> float:
        """
        Wait if necessary to respect rate limit.

        Does not sleep before the first call.
        Sleeps for remaining time if interval hasn't elapsed since last call.

        Returns:
            Seconds actually waited (0 if no wait needed)
        """
        current_time = time.time()

        if self._last_call_time is None:
            # First call - no wait needed
            self._last_call_time = current_time
            self._call_count += 1
            return 0.0

        elapsed = current_time - self._last_call_time
        wait_time = self.interval_seconds - elapsed

        if wait_time > 0:
            logger.debug(f"Rate limiter: waiting {wait_time:.1f}s before next call")
            self.sleep_func(wait_time)
            self._last_call_time = time.time()
        else:
            self._last_call_time = current_time

        self._call_count += 1
        return max(0.0, wait_time)

    def reset(self) -> None:
        """Reset the rate limiter state."""
        self._last_call_time = None
        self._call_count = 0

    @property
    def call_count(self) -> int:
        """Number of calls tracked by this limiter."""
        return self._call_count

    def estimated_total_time(self, num_calls: int) -> float:
        """
        Estimate total time to make N calls with rate limiting.

        Args:
            num_calls: Number of calls to make

        Returns:
            Estimated seconds for all calls (excluding call duration itself)
        """
        if num_calls <= 1:
            return 0.0
        # First call has no wait, subsequent calls wait interval_seconds
        return (num_calls - 1) * self.interval_seconds

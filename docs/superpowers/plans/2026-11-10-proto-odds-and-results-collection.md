# 프로토 배당과 과거 경기 결과 수집 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 배트맨 프로토 승부식의 NBA 승패 배당(과거 회차와 오늘 회차)과 과거 여러 시즌의 경기 결과를 DB에 모으고, 배당 한 줄마다 어느 경기인지 연결한다.

**Architecture:** 기존 ESPN 수집과 같은 구조를 따른다. `src/betman/`에 받아오기(client), 풀어내기(parser), 저장하기(loader)를 나누고, `scripts/`에 과거 회차용과 매일 저녁용 실행 스크립트를 둔다. 받은 원본 응답은 `data/raw/betman/`에 그대로 보관해서 같은 회차를 다시 요청하지 않는다.

**Tech Stack:** Python 3.12, requests, SQLAlchemy, Alembic, pytest. 새 의존성 없음.

**Spec:** `docs/PRD.md` (5장 A, B와 9장). 이 계획은 PRD 8장의 2번이다.

## 소유자용 요약

이 계획이 끝나면 생기는 것:

1. **과거 배당:** 2018년부터 지금까지 프로토 승부식에 나온 NBA 승패 경기의 배당과 결과.
2. **배당이 바뀐 기록:** 배트맨은 판매 중에 배당을 바꾼다. 예를 들어 2025년 11월 26일 보스턴 경기는 2.11로 시작해서 그날 저녁 8시 15분에 1.84로 바뀌었다. 배트맨이 이 변경 이력을 과거 회차에도 남겨 두고 있어서 함께 저장한다. 덕분에 나중에 검증할 때 "저녁 6~10시에 실제로 살 수 있었던 배당"으로 계산할 수 있다.
3. **과거 경기 결과:** 지금은 2025-26 시즌부터만 있다. 2018-19 시즌부터 받아온다.
4. **매일 저녁 수집:** 컴퓨터를 켠 뒤 명령 하나를 실행하면 오늘 회차 배당을 15분마다 저장하고 지난 경기 결과를 채운다.
5. **점검 보고서:** 시즌별로 배당이 몇 경기나 모였는지, 경기와 연결이 안 된 것이 있는지, 배트맨의 승패 결과와 실제 점수가 일치하는지 보여준다.

왜 2018년부터인가 (AI가 정함): 마지막 판정용 두 시즌을 빼고도 모델을 다듬을 시즌이 다섯 개 남는다. 더 과거로 가면 지금의 NBA와 경기 양상이 달라 도움이 줄어든다.

시작 전에 소유자가 할 일: 배트맨 이용약관에서 자동 수집 관련 조항을 읽고 진행 여부를 정한다 (PRD 9장). Task 1~3은 요청을 몇 번만 보내므로 먼저 진행할 수 있다. 과거 회차를 대량으로 받는 Task 4의 실행 단계는 이 확인이 끝난 뒤에 한다.

걸리는 시간: 과거 회차는 약 1,300개이고 차단을 피하려고 20초에 하나씩 받는다. 약 7시간이므로 저녁 이틀에 나눠 받는다. 중간에 꺼도 이어서 받는다.

## Global Constraints

- NBA 승/패만 다룬다. 핸디캡, 언더오버, 홀짝, 다른 종목은 저장하지 않는다 (PRD 6장).
- 자동 구매 기능은 만들지 않는다. 이 계획의 코드는 조회만 한다 (PRD 6장).
- 배트맨 요청은 기본 20초 간격이다. 받은 것은 로컬에 저장하고 다시 요청하지 않는다 (PRD 9장).
- 도구는 평일 오후 6~10시(KST)에만 켜진 컴퓨터에서 돈다. 모든 수집은 중간에 꺼져도 다음 실행에서 이어져야 한다 (PRD 4장).
- 모든 코드 변경에 pytest 테스트를 포함한다. 테스트는 네트워크를 쓰지 않는다 (`CLAUDE.md`).
- DB 구조는 세 곳을 함께 고친다: `src/db/schema.py`, `src/db/ddl/001_create_tables.sql`, `alembic/versions/`.
- 팀 식별은 `src.teams.resolve_team_abbr` 하나만 쓴다.
- `main`에서 직접 작업하지 않는다. 브랜치 `proto-odds-collection`을 만든다.
- `data/`를 지우는 명령은 실행하지 않는다. 10분 넘게 걸리는 명령은 실행 전에 소유자에게 알린다 (`CLAUDE.md`).

## 확인된 배트맨 응답 형식

2026-11-10에 회차 250140을 받아 확인했다.

- 회차 목록: `POST https://www.betman.co.kr/buyPsblGame/inqCacheBuyAbleGameInfoList.do`, 본문 `{"_sbmInfo":{"_sbmInfo":{"debugMode":"false"}}}`. 응답의 `protoGames[]` 중 `gmId == "G101"`인 항목의 `gmTs`가 판매 중인 승부식 회차다.
- 회차 상세: `POST https://www.betman.co.kr/buyPsblGame/gameInfoInq.do`, 본문 `{"gmId":"G101","gmTs":<회차>,"gameYear":"","_sbmInfo":{"_sbmInfo":{"debugMode":"false"}}}`.
- 헤더: `Content-Type: application/json; charset=UTF-8`, `X-Requested-With: XMLHttpRequest`, `Origin: https://www.betman.co.kr`, `Referer: https://www.betman.co.kr/main/mainPage/gamebuy/gameSlip.do?gmId=G101&gmTs=<회차>`.
- 회차 번호 `gmTs`는 `YY0NNN`이다. 250140은 2025년 140회차.
- `compSchedules.keys`가 열 이름, `compSchedules.datas`가 행이다.
- NBA 행: `leagueCode == "BK002"`.
- 승패 행: `handi == 0` (2026년 4월 개편 전). 개편 후는 21이라는 조사 결과가 있으나 직접 확인하지 못했다. Task 1에서 확인한다.
- `homeId`, `awayId`: 영문 약어 (`BOS`, `NY`, `GS`, `PHO` 등).
- `winAllot`은 홈 승 배당, `loseAllot`은 원정 승 배당.
- `gameResult`: `"0"` 홈 승, `"2"` 원정 승. `mchScore`는 `"홈:원정"` (예: `"117:114"`).
- `gameDate`: 경기 시작 시각, `endDate`: 그 경기의 판매 마감 시각. 둘 다 epoch 밀리초.
- `sgl`: `"1"`이면 한경기구매 가능. `"2"`도 가능으로 본다.
- `matchSeq`: 회차 안의 경기 번호.
- `currentLottery.saleStartDate`, `saleEndDate`: 회차 판매 시작과 마감, epoch 밀리초.
- `tooltipList[]`: 배당 변경 이력. `GM_SEQ`는 `matchSeq`와 같다. `BCHG_W_ODDS`/`BCHG_L_ODDS`는 변경 전, `ACHG_W_ODDS`/`ACHG_L_ODDS`는 변경 후 배당에 100을 곱한 정수. `CHG_DTM`은 `YYYYMMDDHHMMSSffffff` 형식의 한국 시간. 회차 250140에서 이력이 있는 148줄 모두 마지막 변경 후 값이 현재 배당과 일치했다.

## Review Focus

1. **수집 중 차단되거나 컴퓨터가 꺼짐:** 다음 실행은 이미 받은 회차를 다시 요청하지 않고 이어서 받아야 한다. 반쯤 쓰인 캐시 파일이 남으면 안 된다. (Task 2, Task 4)
2. **같은 두 팀이 며칠 간격으로 다시 만남:** 배당이 엉뚱한 날짜의 경기에 연결되면 안 된다. 시작 시각이 가장 가까운 경기가 아니라 미국 동부 날짜가 같은 경기에만 연결한다. (Task 3)
3. **취소되거나 무효가 된 경기, 배당이 0인 행:** 걸 수 있는 경기로 저장되면 안 된다. 결과는 `void`로 남긴다. (Task 1)
4. **모르는 팀 약어나 NBA 팀이 아닌 경기 (올스타전 등):** 프로그램이 멈추지 않고 건너뛴 수를 세어 보고한다. (Task 1, Task 3)
5. **2026년 4월 개편 후 회차:** 승패 행의 코드가 달라도 빠짐없이 잡혀야 한다. 못 잡으면 0건으로 조용히 넘어가지 않고 경고를 낸다. (Task 1)

---

### Task 1: 배트맨 응답 풀어내기

**Files:**
- Create: `src/betman/__init__.py`, `src/betman/parser.py`
- Create: `tests/fixtures/betman/round_250140.json`, `tests/fixtures/betman/round_post_revamp.json`
- Create: `docs/data_sources/betman.md`
- Test: `tests/test_betman_parser.py`

**Interfaces:**
- Produces:

```python
MONEYLINE_CODES: frozenset[int]   # {0, 21}; 21은 Step 2에서 확인 후 확정

@dataclass(frozen=True)
class ProtoLine:
    gm_ts: int
    match_seq: int
    tipoff_utc: datetime        # tz-aware UTC
    sale_end_utc: datetime      # tz-aware UTC
    home_abbr: str              # src.teams 표준 약어
    away_abbr: str
    home_odds: float
    away_odds: float
    single_allowed: bool
    result: str | None          # "home" | "away" | "void" | None(아직 결과 없음)
    home_score: int | None
    away_score: int | None

@dataclass(frozen=True)
class OddsChange:
    match_seq: int
    changed_at_utc: datetime
    home_odds_before: float
    away_odds_before: float
    home_odds_after: float
    away_odds_after: float

@dataclass(frozen=True)
class ProtoRound:
    gm_ts: int
    sale_start_utc: datetime | None
    sale_end_utc: datetime | None
    lines: list[ProtoLine]          # NBA 승패만
    changes: list[OddsChange]       # lines에 있는 match_seq의 변경만, 시간순
    skipped: Counter                # 건너뛴 이유별 수: "unknown_team", "no_odds"
    total_rows: int                 # 종목 불문 전체 행 수

def parse_round(payload: dict) -> ProtoRound
```

- [ ] **Step 1: 브랜치를 만들고 과거 회차 fixture를 만든다**

`git switch -c proto-odds-collection`. 위 "확인된 배트맨 응답 형식"대로 회차 250140을 한 번 요청해 받는다. 그 응답에서 다음만 남겨 `tests/fixtures/betman/round_250140.json`으로 저장한다: `gmTs`, `currentLottery`의 `gmTs`/`saleStartDate`/`saleEndDate`, `compSchedules.keys`, `compSchedules.datas` 중 NBA 36행 전부와 NBA가 아닌 행 3개, `tooltipList` 중 `GM_SEQ`가 NBA 행의 `matchSeq`인 항목.

- [ ] **Step 2: 개편 후 회차 fixture를 만들고 승패 코드를 확인한다**

회차 목록 요청으로 현재 `gmTs`를 얻어 상세를 한 번 받고, 같은 방식으로 줄여 `round_post_revamp.json`으로 저장한다. NBA 행을 `handi` 값별로 세어, 배당 두 개가 있고 `winHandi == loseHandi == 0`이며 경기당 한 줄인 코드가 21인지 확인한다. 21이 아니면 실제 값으로 `MONEYLINE_CODES`를 정하고 `docs/data_sources/betman.md`에 적는다. 현재 회차에 NBA가 없으면 다음 평일 저녁에 다시 받는다.

- [ ] **Step 3: 실패하는 테스트를 쓴다**

```python
def test_parse_round_keeps_only_nba_moneyline_lines():
    r = parse_round(load_fixture("round_250140.json"))
    assert r.gm_ts == 250140
    assert [l.match_seq for l in r.lines] == [120, 124, 128, 132, 136, 140, 144, 148, 152]
    assert r.total_rows == 39

def test_parse_round_reads_odds_teams_and_result():
    line = by_seq(parse_round(load_fixture("round_250140.json")), 120)
    assert (line.home_abbr, line.away_abbr) == ("bos", "det")
    assert (line.home_odds, line.away_odds) == (1.84, 1.65)
    assert line.tipoff_utc == datetime(2025, 11, 26, 22, 0, tzinfo=UTC)
    assert line.sale_end_utc == datetime(2025, 11, 26, 14, 0, tzinfo=UTC)
    assert (line.result, line.home_score, line.away_score) == ("home", 117, 114)
    assert line.single_allowed is False

def test_parse_round_away_win_single_allowed_and_alias():
    r = parse_round(load_fixture("round_250140.json"))
    gs = by_seq(r, 144)
    assert (gs.result, gs.home_score, gs.away_score, gs.single_allowed) == ("away", 100, 104, True)
    assert by_seq(r, 152).away_abbr == "phx"          # 배트맨 표기 "PHO"

def test_parse_round_reads_odds_changes_in_utc_order():
    r = parse_round(load_fixture("round_250140.json"))
    bos = [c for c in r.changes if c.match_seq == 120]
    assert len(bos) == 1
    assert (bos[0].home_odds_before, bos[0].away_odds_before) == (2.11, 1.48)
    assert (bos[0].home_odds_after, bos[0].away_odds_after) == (1.84, 1.65)
    assert bos[0].changed_at_utc.strftime("%Y-%m-%d %H:%M") == "2025-11-26 11:15"   # 20:15 KST
    gs = [c for c in r.changes if c.match_seq == 144]
    assert [c.home_odds_after for c in gs] == [1.68, 1.58, 1.41, 1.49]
    assert r.sale_start_utc == datetime(2025, 11, 26, 4, 10, tzinfo=UTC)

def test_parse_round_post_revamp_fixture_has_one_line_per_game():
    r = parse_round(load_fixture("round_post_revamp.json"))
    assert len(r.lines) > 0
    assert len({(l.home_abbr, l.away_abbr, l.tipoff_utc) for l in r.lines}) == len(r.lines)

def test_parse_round_warns_when_nba_rows_exist_but_no_moneyline(caplog):
    payload = load_fixture("round_250140.json")
    set_column(payload, "handi", lambda row, v: 99 if v == 0 else v)
    r = parse_round(payload)
    assert r.lines == []
    assert "NBA rows but no moneyline" in caplog.text

def test_parse_round_void_and_unbettable_rows():
    payload = load_fixture("round_250140.json")
    set_row(payload, match_seq=124, gameResult="4")          # 무효
    set_row(payload, match_seq=128, winAllot=0.0, loseAllot=0.0)
    set_row(payload, match_seq=132, homeId="EAST")           # 올스타 등
    set_row(payload, match_seq=136, gameResult=None, mchScore=None)   # 경기 전
    r = parse_round(payload)
    assert by_seq(r, 124).result == "void"
    assert 128 not in [l.match_seq for l in r.lines] and r.skipped["no_odds"] == 1
    assert 132 not in [l.match_seq for l in r.lines] and r.skipped["unknown_team"] == 1
    assert (by_seq(r, 136).result, by_seq(r, 136).home_score) == (None, None)

def test_parse_round_empty_payload():
    r = parse_round({"gmTs": 130020, "compSchedules": {"keys": [], "datas": []}})
    assert (r.lines, r.changes, r.total_rows, r.sale_start_utc) == ([], [], 0, None)
```

`load_fixture`, `by_seq`, `set_row`, `set_column`은 테스트 파일 안의 작은 도우미다.

- [ ] **Step 4: 실패를 확인한다**

Run: `pytest tests/test_betman_parser.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'src.betman'`

- [ ] **Step 5: `src/betman/parser.py`에 `parse_round`와 위 dataclass를 구현한다**

- `gameResult` 풀이: `"0"`은 `"home"`, `"2"`는 `"away"`, `None`이나 빈 문자열은 `None`, 그 밖의 값은 `"void"`.
- `gameReject`나 `buyReject`가 `"0"`이 아닌 행도 `result="void"`로 둔다 (판매나 적중 처리에서 빠진 경기).
- `CHG_DTM`은 앞 14자리를 `Asia/Seoul` 시간으로 읽어 UTC로 바꾼다.

- [ ] **Step 6: 통과를 확인한다**

Run: `pytest tests/test_betman_parser.py -q`
Expected: 8 passed

- [ ] **Step 7: `docs/data_sources/betman.md`를 쓰고 커밋한다**

위 "확인된 배트맨 응답 형식"과 Step 2의 확인 결과, `result` 값의 뜻을 `docs/data_sources/espn.md`와 같은 형식으로 적는다.

```bash
git add src/betman tests/test_betman_parser.py tests/fixtures/betman docs/data_sources/betman.md
git commit -m "feat: parse Betman Proto round into NBA moneyline lines and odds changes"
```

---

### Task 2: 배트맨에서 받아오기

**Files:**
- Create: `src/betman/client.py`
- Test: `tests/test_betman_client.py`

**Interfaces:**
- Consumes: `RateLimiter` (`src/utils/rate_limiter.py`), `retry_with_backoff` (`src/utils/retry.py`)
- Produces:

```python
DEFAULT_CACHE_DIR = Path("data/raw/betman/rounds")
FINAL_AFTER = timedelta(hours=72)     # 판매 마감 후 이만큼 지나면 더 바뀌지 않는다고 본다

class BetmanBlockedError(Exception): ...

class BetmanClient:
    def __init__(self, cache_dir: Path | None = DEFAULT_CACHE_DIR, interval_seconds: float = 20.0,
                 timeout: float = 30.0, session: requests.Session | None = None,
                 rate_limiter: RateLimiter | None = None): ...
    def list_open_rounds(self) -> list[int]                      # 판매 중인 G101 회차의 gmTs
    def get_round(self, gm_ts: int, now: datetime | None = None, use_cache: bool = True) -> dict
    def is_cached(self, gm_ts: int) -> bool
```

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/test_espn.py`의 `FakeResponse`와 가짜 세션 방식을 그대로 따른다.

```python
def test_get_round_posts_documented_body_and_headers(tmp_path):
    # session.post가 받은 url, json 본문, 헤더가 계획의 "확인된 배트맨 응답 형식"과 같다
    assert call.url == "https://www.betman.co.kr/buyPsblGame/gameInfoInq.do"
    assert call.json == {"gmId": "G101", "gmTs": 250140, "gameYear": "",
                         "_sbmInfo": {"_sbmInfo": {"debugMode": "false"}}}
    assert call.headers["X-Requested-With"] == "XMLHttpRequest"

def test_get_round_caches_closed_round_and_does_not_refetch(tmp_path):
    # saleEndDate가 now보다 72시간 넘게 과거: 두 번째 호출은 네트워크를 쓰지 않는다
    assert session.calls == 1 and client.is_cached(250140)
    assert (tmp_path / "250140.json.gz").exists()

def test_get_round_does_not_cache_recent_round(tmp_path):
    # saleEndDate가 now - 71시간: 캐시하지 않는다
    assert not client.is_cached(260133) and session.calls == 2

def test_get_round_caches_empty_round_only_for_past_years(tmp_path):
    # 행이 0개인 응답: gmTs 연도 < now 연도면 캐시, 같으면 캐시하지 않는다
    assert client.is_cached(240200) and not client.is_cached(260200)

def test_get_round_use_cache_false_always_fetches(tmp_path): ...

def test_cache_write_is_atomic(tmp_path, monkeypatch):
    # 쓰는 도중 예외가 나면 250140.json.gz도 임시 파일도 남지 않는다
    assert list(tmp_path.iterdir()) == []

def test_blocked_when_connection_fails_after_retries(tmp_path):
    # session.post가 계속 ConnectionError: BetmanBlockedError
def test_blocked_when_response_is_not_json(tmp_path): ...
def test_blocked_when_status_code_is_not_success(tmp_path):
    # {"rsMsg": {"statusCode": "E"}}: BetmanBlockedError

def test_list_open_rounds_returns_only_g101(tmp_path):
    # protoGames에 G101(260133)과 G102(260122): [260133]

def test_requests_are_paced(tmp_path):
    # 주입한 RateLimiter의 wait가 네트워크 요청마다 한 번 호출되고, 캐시 적중 때는 호출되지 않는다
```

- [ ] **Step 2: 실패를 확인한다**

Run: `pytest tests/test_betman_client.py -q`
Expected: FAIL, `ModuleNotFoundError`

- [ ] **Step 3: `src/betman/client.py`를 구현한다**

- 캐시 파일은 `<cache_dir>/<gmTs>.json.gz`다 (회차 하나가 약 360KB라 압축한다).
- 쓰기는 같은 폴더의 임시 파일에 쓴 뒤 `os.replace`로 바꾼다.
- 재시도는 `retry_with_backoff(max_retries=2)`를 쓰고, 그래도 실패하면 `BetmanBlockedError`로 감싼다.

- [ ] **Step 4: 통과를 확인한다**

Run: `pytest tests/test_betman_client.py -q`
Expected: 11 passed

- [ ] **Step 5: 커밋한다**

```bash
git add src/betman/client.py tests/test_betman_client.py
git commit -m "feat: add paced, cached Betman Proto client"
```

---

### Task 3: 저장하고 경기와 연결하기

**Files:**
- Modify: `src/db/schema.py`, `src/db/ddl/001_create_tables.sql`, `src/db/repository.py`
- Create: `alembic/versions/003_proto_odds.py`, `src/betman/loader.py`
- Modify: `tests/test_migrations.py` (head 리비전 기대값), `tests/test_db_initialization.py`
- Test: `tests/test_betman_loader.py`

**Interfaces:**
- Consumes: `ProtoRound`, `ProtoLine`, `OddsChange` (Task 1)
- Produces:

```python
# src/db/schema.py
class ProtoLineRecord(Base):        # __tablename__ = "proto_lines", unique (gm_ts, match_seq)
    id, gm_ts, match_seq, game_id (nullable, FK games.game_id), tipoff_utc, sale_end_utc,
    home_team_id (FK teams.id), away_team_id (FK teams.id), home_odds, away_odds,
    single_allowed, result, home_score, away_score, created_at, updated_at

class ProtoOddsSnapshotRecord(Base):  # __tablename__ = "proto_odds_snapshots"
    id, proto_line_id (FK proto_lines.id), observed_at (UTC), home_odds, away_odds,
    source  # "opening" | "change_notice" | "poll"
    # unique (proto_line_id, observed_at, source)

# src/db/repository.py
def upsert_proto_line(self, data: dict) -> ProtoLineRecord
def add_proto_snapshot(self, proto_line_id: int, observed_at: datetime, home_odds: float,
                       away_odds: float, source: str) -> bool      # 이미 있으면 False
def get_proto_lines(self, gm_ts: int | None = None) -> list[ProtoLineRecord]
def get_unsettled_proto_rounds(self, now: datetime) -> list[int]
    # 경기 시작이 지났는데 result가 None인 줄이 있는 회차의 gm_ts
def find_game_by_teams(self, game_date: date, home_team_id: int, away_team_id: int) -> GameRecord | None

# src/betman/loader.py
@dataclass
class StoreStats:
    lines: int = 0; matched: int = 0; unmatched: int = 0; snapshots_added: int = 0

def store_round(repo: DatabaseRepository, parsed: ProtoRound,
                observed_at: datetime | None = None) -> StoreStats
```

`store_round`의 규칙:

- 줄마다 `upsert_proto_line`. 팀은 `repo.get_or_create_team(abbr=...)`으로 얻는다.
- 경기 연결: `tipoff_utc`를 `America/New_York` 날짜로 바꿔 `find_game_by_teams`로 찾는다. 없으면 `game_id`는 `None`이고 `unmatched`에 센다. 날짜를 앞뒤로 넓혀 찾지 않는다.
- `"opening"` 스냅샷: 줄마다 하나. 시각은 `parsed.sale_start_utc`, 값은 그 줄의 첫 변경의 변경 전 배당이고 변경이 없으면 현재 배당이다. `sale_start_utc`가 없으면 만들지 않는다.
- `"change_notice"` 스냅샷: 변경마다 하나. 시각은 `changed_at_utc`, 값은 변경 후 배당.
- `"poll"` 스냅샷: `observed_at`이 주어지고 줄의 `result`가 `None`일 때만 현재 배당으로 하나.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

```python
def test_store_round_inserts_lines_and_links_games(repo):
    # games에 2025-11-26 bos(홈)-det 경기를 넣어 둔다 (ESPN 날짜는 미국 동부 기준)
    stats = store_round(repo, parse_round(load_fixture("round_250140.json")))
    assert (stats.lines, stats.matched, stats.unmatched) == (9, 1, 8)
    line = one(repo.get_proto_lines(250140), match_seq=120)
    assert line.game_id == BOS_DET_GAME_ID and (line.home_odds, line.result) == (1.84, "home")

def test_store_round_is_idempotent(repo):
    # 같은 회차를 두 번 저장해도 줄 9개, 두 번째 실행의 snapshots_added == 0

def test_store_round_writes_opening_and_change_snapshots(repo):
    # match_seq 120: opening (2.11, 1.48) @ 2025-11-26 04:10 UTC, change_notice (1.84, 1.65) @ 11:15 UTC
    # match_seq 124 (변경 없음): opening (2.92, 1.24) 하나뿐

def test_store_round_poll_snapshot_only_for_unsettled_lines(repo):
    # observed_at을 주면: result가 None인 줄만 source="poll" 스냅샷이 생긴다

def test_rematch_two_days_later_links_to_same_day_game_only(repo):
    # games: 11-26 bos-det, 11-28 bos-det. 11-26 22:00 UTC 줄은 11-26 경기에만 연결된다

def test_late_tipoff_uses_us_eastern_date(repo):
    # tipoff 2025-11-27 03:00 UTC (동부 11-26 22:00) 줄은 date 2025-11-26 경기에 연결된다

def test_swapped_home_away_is_not_linked(repo):
    # games에 det(홈)-bos만 있으면 bos(홈)-det 줄은 unmatched

def test_updated_round_overwrites_result_and_odds(repo):
    # 처음엔 result None, 다시 저장할 때 "home"과 점수가 들어간다

def test_get_unsettled_proto_rounds(repo):
    # 경기 시작이 지났고 result None인 줄이 있는 회차만 돌려준다

def test_alembic_head_creates_proto_tables(tmp_path):
    # upgrade head 후 proto_lines, proto_odds_snapshots 테이블과 유니크 제약이 있다

def test_raw_ddl_includes_proto_tables(tmp_path):
    # tests/test_db_initialization.py의 test_raw_ddl_includes_prediction_storage와 같은 방식
```

- [ ] **Step 2: 실패를 확인한다**

Run: `pytest tests/test_betman_loader.py tests/test_migrations.py tests/test_db_initialization.py -q`
Expected: 새 테스트 FAIL

- [ ] **Step 3: 스키마 세 곳과 repository, loader를 구현한다**

`alembic/versions/003_proto_odds.py`는 `002_predictions.py`의 형식(이미 테이블이 있으면 건너뜀, `down_revision = "002_predictions"`)을 따른다. `tests/test_migrations.py`에서 head를 `"002_predictions"`로 기대하는 두 곳(187행, 198행 부근)을 `"003_proto_odds"`로 고친다.

- [ ] **Step 4: 전체 테스트 통과를 확인한다**

Run: `pytest -q`
Expected: 전부 통과

- [ ] **Step 5: 커밋한다**

```bash
git add src/db src/betman/loader.py alembic/versions/003_proto_odds.py tests
git commit -m "feat: store Proto lines and odds snapshots linked to games"
```

---

### Task 4: 과거 회차와 과거 시즌 받아오기

**Files:**
- Create: `scripts/backfill_proto.py`
- Test: `tests/test_backfill_proto.py`

**Interfaces:**
- Consumes: `BetmanClient`, `BetmanBlockedError` (Task 2), `parse_round` (Task 1), `store_round` (Task 3)
- Produces:

```python
EMPTY_ROUNDS_TO_STOP = 10     # 한 해에서 빈 회차가 이만큼 이어지면 그 해는 끝
BLOCK_COOLDOWN_SECONDS = 600

@dataclass
class ProtoBackfillStats:
    rounds_fetched: int = 0; rounds_from_cache: int = 0; rounds_empty: int = 0
    lines: int = 0; matched: int = 0; unmatched: int = 0; blocked: bool = False
    def summary(self) -> str

class ProtoBackfiller:
    def __init__(self, client: BetmanClient, repo: DatabaseRepository | None,
                 sleep_func: Callable[[float], None] = time.sleep): ...
    def run(self, year_from: int, year_to: int, now: datetime | None = None) -> ProtoBackfillStats

def main(argv: list[str] | None = None) -> int     # 0 완료, 1 오류, 2 차단되어 중단
```

CLI: `python -m scripts.backfill_proto [--year-from 2014] [--year-to <올해>] [--interval 20] [--dry-run]`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

가짜 client로 한다 (`get_round`가 회차별로 준비한 payload를 돌려주거나 `BetmanBlockedError`를 낸다).

```python
def test_run_walks_rounds_until_ten_consecutive_empty():
    # 2025년에 1~3회차만 있음: 250001..250013까지 13번 요청하고 끝난다
def test_gap_shorter_than_ten_does_not_stop_the_year():
    # 1~3회차, 4~8 비어 있음, 9회차 있음: 9회차까지 저장한다
def test_rounds_are_iterated_newest_year_first():
    # year_from=2024, year_to=2025: 2025년 회차를 먼저 요청한다
def test_block_cools_down_once_then_stops_with_exit_code_2():
    # 첫 차단: sleep_func(600) 후 같은 회차 재시도. 연속 두 번째 차단: stats.blocked, main() == 2
def test_rerun_after_block_does_not_refetch_cached_rounds():
    # is_cached가 True인 회차는 rounds_from_cache로 세고 간격 대기 없이 넘어간다
def test_dry_run_writes_nothing():
def test_summary_reports_unmatched_lines():
```

- [ ] **Step 2: 실패를 확인한다**

Run: `pytest tests/test_backfill_proto.py -q`
Expected: FAIL, `ModuleNotFoundError`

- [ ] **Step 3: `scripts/backfill_proto.py`를 구현한다**

`scripts/backfill_espn.py`의 구조(Stats dataclass, Backfiller 클래스, `main`)를 따른다. 회차 번호는 `(year % 100) * 10000 + n`이다.

- [ ] **Step 4: 통과를 확인하고 커밋한다**

Run: `pytest tests/test_backfill_proto.py -q`
Expected: 7 passed

```bash
git add scripts/backfill_proto.py tests/test_backfill_proto.py
git commit -m "feat: add resumable Proto round backfill"
```

- [ ] **Step 5: 과거 시즌 경기 결과를 받는다 (실행 전 소유자에게 알린다. 30분 안팎)**

Run: `python -m scripts.backfill_espn --start-date 2014-10-01 --end-date 2025-09-30`
Expected: `Days requested: 4018 (failed: 0)`, `Games failed: 0`. 이어서 `python -m scripts.validate_data`로 중복과 누락을 점검한다.

- [ ] **Step 6: 과거 회차를 받는다 (소유자의 약관 확인 후. 약 7시간, 저녁 이틀)**

Run: `python -m scripts.backfill_proto --year-from 2014`
Expected: 종료 코드 0과 요약. 종료 코드 2면 차단된 것이므로 다음 날 같은 명령을 다시 실행한다. 20초 간격에서도 차단이 반복되면 `--interval 40`으로 올린다.

---

### Task 5: 매일 저녁 수집

**Files:**
- Create: `scripts/collect_proto.py`
- Modify: `Makefile` (`evening` 타깃 추가)
- Test: `tests/test_collect_proto.py`

**Interfaces:**
- Consumes: `BetmanClient` (Task 2), `parse_round` (Task 1), `store_round`, `get_unsettled_proto_rounds` (Task 3)
- Produces:

```python
def collect_once(client: BetmanClient, repo: DatabaseRepository, now: datetime) -> StoreStats
    # 1) 판매 중 회차: 캐시 없이 받아 store_round(observed_at=now)
    # 2) 결과가 안 채워진 회차: 캐시 없이 받아 store_round()
def run_loop(client, repo, every_seconds: float, until: time | None,
             sleep_func=time.sleep, now_func=...) -> int      # 실행한 횟수
def main(argv: list[str] | None = None) -> int
```

CLI: `python -m scripts.collect_proto [--loop] [--every 900] [--until 22:00]`
`make evening`: `python -m scripts.backfill_espn --days 7 --days-ahead 7`을 한 번 실행한 뒤 `python -m scripts.collect_proto --loop --every 900 --until 22:00`을 실행한다. `--until`은 한국 시간이다.

자동 시작(컴퓨터를 켜면 저절로 실행)은 이 계획에 넣지 않는다. 화면을 만드는 계획(PRD 5장 E)에서 정한다. 그때까지는 `make evening`을 직접 실행한다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

```python
def test_collect_once_stores_open_round_with_poll_snapshot():
    # 판매 중 회차의 결과 없는 줄마다 source="poll", observed_at=now 스냅샷이 하나 생긴다
def test_collect_once_refreshes_unsettled_rounds_without_cache():
    # DB에 결과 없는 지난 회차가 있으면 use_cache=False로 다시 받아 result가 채워진다
def test_collect_once_same_round_open_and_unsettled_is_fetched_once():
def test_collect_once_with_no_open_rounds_returns_zero_stats():
def test_run_loop_stops_at_until_time():
    # until=22:00 KST, now_func가 21:40, 21:55, 22:10을 차례로 돌려주면 두 번 실행하고 끝난다
def test_run_loop_survives_blocked_cycle():
    # 한 번의 BetmanBlockedError는 기록만 하고 다음 주기를 계속한다
def test_main_without_loop_runs_once_and_returns_zero():
```

- [ ] **Step 2: 실패를 확인한다**

Run: `pytest tests/test_collect_proto.py -q`
Expected: FAIL, `ModuleNotFoundError`

- [ ] **Step 3: `scripts/collect_proto.py`와 `Makefile`의 `evening` 타깃을 구현한다**

- [ ] **Step 4: 통과를 확인한다**

Run: `pytest tests/test_collect_proto.py -q`
Expected: 7 passed

- [ ] **Step 5: 실제로 한 번 돌려 본다**

Run: `python -m scripts.collect_proto`
Expected: 종료 코드 0. 판매 중 회차에 NBA 경기가 있으면 `proto_odds_snapshots`에 `source='poll'` 행이 생긴다.

- [ ] **Step 6: 커밋한다**

```bash
git add scripts/collect_proto.py Makefile tests/test_collect_proto.py
git commit -m "feat: add evening Proto odds collection loop"
```

---

### Task 6: 점검 보고서와 문서

**Files:**
- Create: `src/betman/coverage.py`, `scripts/proto_coverage.py`
- Modify: `docs/data_sources/betman.md`, `docs/PRD.md` (9장, 11장), `README.md` (Run, Structure)
- Test: `tests/test_betman_coverage.py`

**Interfaces:**
- Consumes: `ProtoLineRecord`, `GameRecord` (Task 3)
- Produces:

```python
@dataclass(frozen=True)
class SeasonCoverage:
    season: int               # 시작 연도. games.season과 같은 뜻
    games: int                # 그 시즌 완료 경기 수
    lines: int                # 연결된 배당 줄 수
    games_with_line: int
    single_allowed: int
    mean_overround: float     # 1/home_odds + 1/away_odds 의 평균
    result_mismatches: int    # 배트맨 result와 점수로 본 승자가 다른 줄 수 (void 제외)
    overtime_games: int       # 연결된 경기 중 status "After Over Time"
    overtime_mismatches: int  # 그중 결과가 다른 줄 수

def season_coverage(repo: DatabaseRepository) -> list[SeasonCoverage]
def unmatched_lines(repo: DatabaseRepository) -> list[ProtoLineRecord]
```

CLI: `python -m scripts.proto_coverage`는 시즌별 표와 연결 안 된 줄 수를 출력하고, 같은 내용을 `runs/<timestamp>_proto_coverage/coverage.json`에 쓴다.

- [ ] **Step 1: 실패하는 테스트를 쓴다**

```python
def test_season_coverage_counts_and_overround(repo):
    # 2025 시즌 완료 경기 3개, 그중 2개에 배당 (1.84/1.65, 2.92/1.24)
    c = one(season_coverage(repo), season=2025)
    assert (c.games, c.lines, c.games_with_line) == (3, 2, 2)
    assert c.mean_overround == pytest.approx((1/1.84 + 1/1.65 + 1/2.92 + 1/1.24) / 2)

def test_result_mismatch_is_counted(repo):
    # 줄의 result "home", 연결된 경기는 원정 승: result_mismatches == 1
def test_void_lines_are_not_mismatches(repo):
def test_overtime_game_agreement(repo):
    # status "After Over Time"이고 결과가 같은 경기: overtime_games == 1, overtime_mismatches == 0
def test_two_lines_for_one_game_count_one_game(repo):
    # 같은 경기가 두 회차에 나오면 lines == 2, games_with_line == 1
def test_unmatched_lines_lists_lines_without_game(repo):
```

- [ ] **Step 2: 실패를 확인한다**

Run: `pytest tests/test_betman_coverage.py -q`
Expected: FAIL, `ModuleNotFoundError`

- [ ] **Step 3: `src/betman/coverage.py`와 `scripts/proto_coverage.py`를 구현한다**

- [ ] **Step 4: 통과를 확인한다**

Run: `pytest -q && ruff check . && ruff format --check .`
Expected: 전부 통과

- [ ] **Step 5: Task 4의 수집이 끝난 뒤 보고서를 실행하고 문서에 반영한다**

Run: `python -m scripts.proto_coverage`

결과로 다음을 고친다.

- `docs/data_sources/betman.md`: 시즌별 표, 연결 안 된 줄의 원인.
- `docs/PRD.md` 9장: "NBA 승패가 연장전을 포함하는지"를 `overtime_mismatches` 결과로 확인됨 또는 아님으로 고친다. "과거 회차의 배당이 어느 시점 값인지"는 변경 이력이 있어 시점별 배당을 알 수 있다는 내용으로 고친다.
- `docs/PRD.md` 11장: 배당 데이터 현황과 `src/betman/` 행을 추가한다.
- `README.md`: 실행 명령과 구조 표에 추가한다.

`result_mismatches`가 0이 아니면 원인을 조사해 문서에 적고 소유자에게 보고한다. 숫자를 맞추려고 데이터를 고치지 않는다.

- [ ] **Step 6: 커밋한다**

```bash
git add src/betman/coverage.py scripts/proto_coverage.py tests/test_betman_coverage.py docs README.md
git commit -m "feat: add Proto coverage report and document Betman data source"
```

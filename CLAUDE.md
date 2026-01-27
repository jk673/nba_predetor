# NBA Win Predictor — Claude Code Project Memory

## Skills
- NBA API: '.claude/skills/nba-api/SKILL.md'

## Context / Goal
- This repo builds an NBA win prediction system.
- Primary goals:
  1) Reliable data ingestion + feature pipeline
  2) Train/evaluate models (baseline -> improved)
  3) Serve predictions via an API (and/or batch CLI)
  4) Reproducible experiments + clear documentation

## Dev Environment (assumed)
- OS: Windows host + WSL2 (Ubuntu 24.04)
- Editor: VS Code (WSL Remote)
- Python: 3.12.3
- PyTorch: 2.11.0.dev* (CUDA 12.8)
- GPU: NVIDIA RTX 5090 (primary), RAM 96GB

## Repo Map (update if different)
- src/                : core python package
- src/ingest/         : data ingestion (API, scraping, caching)
- src/features/       : feature engineering, dataset building
- src/models/         : training/inference code
- src/eval/           : evaluation + calibration + metrics
- src/api/            : FastAPI (or similar) serving layer
- scripts/            : runnable scripts (train, backfill, eval)
- tests/              : pytest (unit tests)
- tests/integration/  : 통합 테스트 (데이터 파이프라인 검증)
- data/               : local cache (ignored), raw/interim/processed
- notebooks/          : exploration (avoid core logic here)
- docs/               : design notes & decisions

## Non-negotiables
- Do NOT silently change dataset semantics or labels. If label definition changes, document it in docs/ and update tests.
- Prefer small, testable commits. Don't mix refactors with feature changes unless necessary.
- Before proposing "smart" model upgrades, first create a baseline that is:
  - reproducible
  - logged (metrics)
  - has train/val split logic documented
- Any new dependency: explain why, and keep it minimal.

## Testing Requirements (MANDATORY)
**Every code change MUST include corresponding pytest tests.**

### Rules
1. **기능 변경 시 반드시 관련 pytest를 추가/수정해야 한다.**
2. **Acceptance Criteria(AC) 항목마다 최소 1개의 테스트 케이스가 있어야 한다.**
3. **테스트가 필요 없는 경우(문서만 변경 등), PR/커밋 메시지에 `NO_TESTS_NEEDED:` 사유를 명시해야 한다.**

### Test File Convention
- 테스트 파일 위치: `tests/` 디렉토리
- 파일명: `test_<module_name>.py`
- 함수명: `test_<behavior_description>`

### What to Test
- 새로운 함수/클래스 → 단위 테스트
- API 엔드포인트 → 통합 테스트
- 데이터 처리 로직 → 입출력 검증 테스트
- 에러 핸들링 → 예외 케이스 테스트

### Integration Tests (데이터 파이프라인 검증)
- **PRD 참조**: `docs/PRD_DATA_PIPELINE_INTEGRATION_TEST.md`
- **테스트 파일 위치**: `tests/integration/`
- **영역별 테스트 파일**:

| 파일 | 영역 | Jira 이슈 |
|------|------|-----------|
| `test_data_completeness.py` | 데이터 수집 완전성 | NBA11-230 |
| `test_automation.py` | 자동화 파이프라인 | NBA11-231 |
| `test_duplicate_handling.py` | 중복 데이터 처리 | NBA11-232 |
| `test_missing_detection.py` | 누락 데이터 탐지 | NBA11-233 |
| `test_data_quality.py` | 데이터 품질 | NBA11-234 |

### CI Enforcement
- GitHub Actions에서 `src/` 코드 변경 시 `tests/` 변경이 없으면 **PR이 실패**한다.
- 이 규칙은 Branch Protection으로 강제되므로, 테스트 없이는 merge 불가.

### Testing Tips
- **SQLite 호환성**: Raw SQL에서 `IN :param` 사용 시 tuple 파라미터가 SQLite에서 동작하지 않음 → ORM 쿼리 사용 권장
- **Fixture 의존성**: `sample_games`는 `sample_teams`에 의존하므로 함께 사용해야 FK 제약 통과
- **GameRecord 생성**: hybrid_property가 아닌 실제 컬럼명 사용 (위 Database Schema 섹션 참조)

## Commands (edit to match this repo)
### Setup
- Create venv:
  - python -m venv .venv && source .venv/bin/activate
- Install:
  - pip install -U pip
  - pip install -r requirements.txt
### Quality
- Format:
  - ruff format .
- Lint:
  - ruff check .
- Tests:
  - pytest -q
### Integration Tests
- All:
  - pytest tests/integration/ -v --tb=short
- By area:
  - pytest tests/integration/test_data_completeness.py -v
  - pytest tests/integration/test_automation.py -v
  - pytest tests/integration/test_duplicate_handling.py -v
  - pytest tests/integration/test_missing_detection.py -v
  - pytest tests/integration/test_data_quality.py -v
### Run
- Train:
  - python -m scripts.train --config configs/default.yaml
- Evaluate:
  - python -m scripts.eval --run-id <ID>
- API:
  - uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload

## Coding Style
- Python:
  - type hints for public functions
  - dataclasses / pydantic for structured configs
  - clear docstrings for pipeline steps
- Files:
  - keep functions small; separate IO vs pure transforms
- Logging:
  - use structured logs; write metrics to a run directory (e.g., runs/<timestamp>/)

## Database Schema Conventions

### GameRecord 테이블
- **실제 컬럼**: `date`, `home_score`, `away_score`, `status`
- **Hybrid Properties (읽기 전용 별칭)**: `game_date`, `home_team_score`, `away_team_score`, `is_completed`

⚠️ 테스트나 코드에서 GameRecord 생성 시 반드시 **실제 컬럼명**을 사용해야 함:
```python
# ✅ 올바른 사용
GameRecord(
    date=datetime.combine(target_date, datetime.min.time()),
    home_score=110,
    away_score=105,
    status="Finished",
)

# ❌ 잘못된 사용 (hybrid_property는 setter가 없음)
GameRecord(
    game_date=...,        # AttributeError
    home_team_score=...,  # AttributeError
    is_completed=True,    # AttributeError
)
```

### Foreign Key 관계
- `games.home_team_id` → `teams.id` (Integer PK)
- `games.away_team_id` → `teams.id` (Integer PK)
- **주의**: `teams.team_id`는 String 타입 외부 ID이므로 FK 조인에 사용하면 안 됨

## Validation Module Architecture

### 계층 구조
```
src/validation/
├── queries.py          # ValidationQueries - 저수준 DB 쿼리
├── query_validator.py  # QueryValidator - 체크 메서드 래퍼
├── main_validator.py   # MainValidator - 오케스트레이션 + 알림
└── ...
```

### 새로운 Validation Check 추가 절차
1. `ValidationQueries`에 쿼리 메서드 추가 (`queries.py`)
2. `QueryValidator`에 래퍼 메서드 추가 (`query_validator.py`)
3. `run_all_checks()`에 체크 연결 + config 조건 추가
4. `MainValidator._detect_alerts_only()`에 알림 감지 추가
5. `configs/validation.yaml`에 설정 항목 추가
6. 테스트 추가 (`tests/test_validation.py` 또는 `tests/validation/`)

### 현재 Validation Checks (5개)
| Check | 설명 |
|-------|------|
| `duplicate_games` | 중복 game_id 검출 |
| `game_count` | 예상 vs 실제 경기 수 비교 |
| `data_freshness` | 데이터 신선도 (최근 업데이트 시간) |
| `orphaned_records` | 유효하지 않은 team 참조 검출 |
| `data_completeness` | 완료된 경기의 점수 데이터 누락 검출 |

### 테스트 ID 매핑 (통합 테스트)
| 영역 | Jira 이슈 | 테스트 ID | 하위 작업 |
|------|-----------|----------|----------|
| 데이터 수집 완전성 | NBA11-230 | A-1-x ~ A-3-x | NBA11-235, 236, 237 |
| 자동화 파이프라인 | NBA11-231 | B-1-x ~ B-2-x | NBA11-238, 239 |
| 중복 데이터 처리 | NBA11-232 | C-1-x ~ C-2-x | NBA11-240, 241 |
| 누락 데이터 탐지 | NBA11-233 | D-1-x ~ D-2-x | NBA11-243, 244 |
| 데이터 품질 | NBA11-234 | E-1-x ~ E-2-x | NBA11-245, 246 |

## Data & Modeling Guidelines
- Ingestion:
  - cache raw API responses (json) under data/raw/ (gitignored)
  - create deterministic processed datasets under data/processed/
- Splits:
  - time-aware split is preferred (avoid leakage)
- Baselines first:
  - Elo / logistic regression baseline before heavy models
- GPU usage:
  - keep training batch size configurable
  - allow CPU fallback without code changes

## Workflow with Claude Code
When I ask you to implement something:
1) Restate the plan in 5-10 bullet points.
2) Identify affected files.
3) Implement with minimal diff and add tests.
4) Run the smallest relevant checks (unit tests / a quick script).
5) Summarize changes + how to verify.

## Safety / Guardrails
Never run destructive commands (rm -rf, deleting data/) unless I explicitly ask.
If a command might take >10 minutes (large training), ask me before running it.
If you are unsure about project conventions, inspect existing files first and follow them.

## Handy References
- See @README for project overview.
- See @docs/ for design decisions and conventions.
- See @docs/PRD_DATA_PIPELINE_INTEGRATION_TEST.md for integration test specs.

---

## NBA Data API Reference

이 프로젝트는 **nba_api** ([swar/nba_api](https://github.com/swar/nba_api))를 사용하여 NBA.com에서 데이터를 수집합니다.

### Quick Reference
- **패키지**: `nba_api`
- **설치**: `pip install nba_api`
- **인증**: 불필요 (NBA.com 공개 API 사용)

### 주요 사용 엔드포인트
| 기능 | 모듈 | 클래스 |
|------|------|--------|
| 경기 일정/결과 | `nba_api.stats.endpoints` | `LeagueGameLog`, `ScoreboardV2` |
| 팀 정보 | `nba_api.stats.static` | `teams` |
| 선수 정보 | `nba_api.stats.static` | `players` |
| 팀 스탯 | `nba_api.stats.endpoints` | `TeamDashboardByGeneralSplits` |
| 선수 스탯 | `nba_api.stats.endpoints` | `PlayerDashboardByGeneralSplits` |
| 순위 | `nba_api.stats.endpoints` | `LeagueStandings` |

### 상세 사용법
⚠️ **nba_api 사용과 관련된 상세 사항은 Skills 문서를 참조하세요:**

```
.claude/skills/nba-api/SKILL.md
```

Skills 문서에서 다루는 내용:
- 엔드포인트별 상세 파라미터
- Rate Limiting 및 딜레이 처리
- 에러 핸들링 패턴
- 코드 예시 및 Best Practices
- 시즌/날짜 포맷 규칙

### 주의사항
- NBA.com API는 Rate Limiting이 있으므로 요청 간 적절한 딜레이 필요
- 시즌 포맷: `"2024-25"` (문자열)
- 일부 엔드포인트는 시즌 중에만 데이터 반환

---

## 현재 실행 계획


## 현재 까지 구현된 아키텍처
- ./docs/ARCHITECTURE.md를 참고하세요

## Elo 초기화 정책
- ./docs/elo-reset-policy.md를 참고하세요

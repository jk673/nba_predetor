# NBA Win Predictor — Claude Code Project Memory

## PRD first (MANDATORY)
- **Read `docs/PRD.md` before starting any work.** It is the source of truth for what this project is for and what is out of scope.
- Purpose in one line: make money on Betman Proto 승부식 NBA win/loss bets by comparing our win probabilities against Proto odds. Prediction accuracy is a means, not the goal.
- Every plan must say which item of PRD section 5 it serves. If none fits, do not build it; ask the owner.
- Write plans and reports in plain Korean. Explain any new term in one line the first time it appears.
- Introducing a new prediction method or a new kind of data requires the owner's approval. Tuning numbers inside an approved method does not; report what changed and how the validation numbers moved.
- Requests that fall under PRD section 6 (things we do not build) require changing the PRD first.

## Context / Goal
- This repo builds an NBA win prediction system (see `docs/PRD.md` for the purpose it serves).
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
- src/predict/        : offline Elo prediction CLI (ML models are not implemented)
- src/eval/           : evaluation + calibration + metrics
- dashboard/          : Streamlit view of saved predictions
- scripts/            : runnable scripts (train, backfill, eval)
- tests/              : pytest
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

### CI Enforcement
- GitHub Actions에서 `src/` 코드 변경 시 `tests/` 변경이 없으면 **PR이 실패**한다.
- 이 규칙은 Branch Protection으로 강제되므로, 테스트 없이는 merge 불가.

## Commands (edit to match this repo)
### Setup
- Create venv:
  - python -m venv .venv && source .venv/bin/activate
- Install:
  - pip install -U pip
  - pip install -e ".[dev]"
### Quality
- Format:
  - ruff format .
- Lint:
  - ruff check .
- Tests:
  - pytest -q
### Run
- Collect schedules (external API):
  - python -m scripts.backfill_schedule
- Predict stored games:
  - python -m src.predict
- Dashboard:
  - streamlit run dashboard/app.py

## Coding Style
- Python:
  - type hints for public functions
  - dataclasses / pydantic for structured configs
  - clear docstrings for pipeline steps
- Files:
  - keep functions small; separate IO vs pure transforms
- Logging:
  - use structured logs; write metrics to a run directory (e.g., runs/<timestamp>/)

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
- Never run destructive commands (rm -rf, deleting data/) unless I explicitly ask.
- If a command might take >10 minutes (large training), ask me before running it.
- If you are unsure about project conventions, inspect existing files first and follow them.

## Handy References
- See @README for project overview.
- See @docs/ for design decisions and conventions.

---

## StatPal API Reference

이 프로젝트는 **StatPal Sports Data API**를 사용하여 NBA 데이터를 수집합니다.

### Quick Reference
- **Base URL**: `https://statpal.io/api/v1/nba/`
- **인증**: Query param `access_key` (UUID4 형식)
- **환경변수**: `STATPAL_API_KEY`

### 엔드포인트 요약
| 기능 | Endpoint | 업데이트 주기 |
|------|----------|--------------|
| 라이브 스코어 | `/livescores` | 15초 |
| 일별 경기 | `/daily/{d-7~d7}` | 12시간 |
| 시즌 스케줄 | `/season-schedule` | 1시간 |
| 순위 | `/standings` | 1시간 |
| 로스터 | `/rosters/{team_abbr}` | 1시간 |
| 팀 스탯 | `/team-stats/{team_abbr}` | 1시간 |
| 부상 정보 | `/injuries/{team_abbr}` | 1시간 |
| 프리게임 배당 | `/odds` | 30분 |

### 팀 약어
```
atl bos cha chi cle dal den det gs hou ind lac lal mem mia mil min nj no ny okc orl phi phx por sa sac tor utah wsh
```

### Rate Limits
- Live 계열: 15초 간격 준수
- 기타: 시간당 ~10회 이내
- 429 에러 시 exponential backoff 적용

### 상세 문서
StatPal API 관련 작업 시 아래 문서를 참조하세요:
- **API 치트시트**: `STATPAL_API.md` (루트 폴더)
- **Quick Start Guide**: `STATPAL_API/Quick_Start_Guide/` 폴더
- **API 엔드포인트 상세**: `STATPAL_API/Features_Included/` 폴더

> **Claude Code 지시**: StatPal API를 활용하는 코드 작성 시, 위 폴더의 마크다운 파일을 Read 도구로 읽어서 정확한 API 스펙(엔드포인트, 응답 구조, 에러 처리 등)을 확인하세요.

## Development workflow
- Develop and review changes in Git and GitHub without Jira integration.
- No Jira issue key is required in branch names, commits, or PR titles.
- CI runs offline pytest tests; external API integration tests are opt-in.

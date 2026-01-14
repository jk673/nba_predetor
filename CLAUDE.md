# NBA Win Predictor — Claude Code Project Memory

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
- tests/              : pytest
- data/               : local cache (ignored), raw/interim/processed
- notebooks/          : exploration (avoid core logic here)
- docs/               : design notes & decisions

## Non-negotiables
- Do NOT silently change dataset semantics or labels. If label definition changes, document it in docs/ and update tests.
- Prefer small, testable commits. Don’t mix refactors with feature changes unless necessary.
- Before proposing “smart” model upgrades, first create a baseline that is:
  - reproducible
  - logged (metrics)
  - has train/val split logic documented
- Any new dependency: explain why, and keep it minimal.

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
- **API 치트시트**: [[STATPAL_API]] (루트 폴더)
- **엔드포인트 상세**: `StatPal API/Features Included/` 폴더
- **Quick Start**: `StatPal API/Quick Start Guide/` 폴더

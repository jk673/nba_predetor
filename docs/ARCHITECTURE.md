## 개요

이 프로젝트의 코어 패키지는 `src/` 아래에 있으며, **도메인 기준으로 모듈이 분리**되어 있습니다. 예측 파이프라인은 nba_api 데이터 수집 → Elo 베이스라인(P0) → 피처 추출 → (옵션) ML 보정 → DB 저장 흐름으로 동작합니다.

---

## 디렉터리 구조(도메인 분리)

- `src/nba_api_client/`
  - nba_api 및 nbainjuries **API client** (캐싱 포함)
  - 팀 매퍼, 응답 파싱
- `src/db/`
  - `schema.py`: **SQLAlchemy ORM 스키마**
  - `repository.py`: **Repository facade**(DB 접근 단일 진입점)
  - `ddl/`: Raw DDL helper
- `alembic/`
  - DB **마이그레이션**
- `src/elo/`
  - Elo rating engine (`engine.py`)
- `src/features/`
  - Feature extractor 모음
- `src/predict/`
  - Prediction runner CLI
  - 파이프라인 오케스트레이션 엔트리포인트: `src/predict/__init__.py`
- `src/eval/`
  - Metrics/평가 지표
- `src/validation/`
  - Data QA/alerts
  - CLI: `src/validation/main_validator.py`
  - Query checks / Report generation / (옵션) notifications
- `src/utils/`
  - Retry / Rate limit / Hashing 등 공통 유틸
- `src/teams.py`
  - 팀 상수(Team constants)
- `dashboard/`
  - Streamlit UI: `dashboard/app.py`
- `scripts/`, `scripts/ingest/`
  - Ingestion/collection 스크립트(nba_api client 호출 → DB 적재)
- `configs/`
  - 설정 파일(e.g. `configs/validation.yaml`)
- `tests/`
  - 테스트

---

## 예측 파이프라인(엔드투엔드 흐름)

오케스트레이션: `src/predict/__init__.py`

1. **게임 데이터 수집**
   - nba_api에서 게임을 fetch (`src/nba_api_client/`)
2. **Elo 베이스라인(P0) 계산**
   - `src/elo/engine.py`
3. **피처 추출**
   - `src/features/*`
4. **(옵션) ML 보정**
   - Elo 기반 예측을 ML로 보정하는 단계(선택)
5. **예측 결과 저장**
   - `src/db/repository.py`를 통해 DB에 persist

---

## 저장소/DB 레이어

- ORM 모델: `src/db/schema.py`
- 접근 계층: `src/db/repository.py` (facade)
- 마이그레이션: `alembic/`
- DDL 유틸: `src/db/ddl/`

---

## 검증(Validation) 서브시스템

- 위치: `src/validation/*`
- 기능:
  - Query 기반 체크
  - 리포트 생성
  - (옵션) 알림
- CLI:
  - `src/validation/main_validator.py`

---

## UI(Dashboard)

- Streamlit 앱: `dashboard/app.py`
- DB에서 predictions/ratings를 읽고, 표시용으로 Elo 엔진을 사용
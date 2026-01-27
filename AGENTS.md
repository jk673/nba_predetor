# AGENTS.md - NBA Win Predictor

## 프로젝트 개요

NBA 경기 승패를 예측하는 머신러닝 시스템입니다.
Elo 레이팅 시스템과 ML 모델을 결합한 하이브리드 접근 방식을 사용합니다.

## 기술 스택

- **언어**: Python 3.12.3
- **ML**: LightGBM, XGBoost, PyTorch (CUDA 12.8)
- **데이터**: Pandas, NumPy, SQLAlchemy
- **설정 관리**: dataclasses, Pydantic
- **API 서버**: FastAPI (uvicorn)
- **UI**: Streamlit
- **외부 API**: nba_api, nbainjuries (NBA 통계 및 부상 정보)
- **마이그레이션**: Alembic

## 디렉토리 구조

```
src/
├── ingest/      # 데이터 수집 (API, 스크래핑, 캐싱)
├── features/    # 피처 엔지니어링, 데이터셋 빌드
├── models/      # 학습/추론 코드
├── eval/        # 평가, 캘리브레이션, 메트릭
├── api/         # FastAPI 서빙 레이어
├── elo/         # Elo 레이팅 시스템
└── db/          # 데이터베이스 ORM

scripts/         # 실행 스크립트 (train, backfill, eval)
tests/           # pytest
data/            # raw/interim/processed (gitignored)
notebooks/       # 탐색용 (핵심 로직 금지)
docs/            # 설계 문서 및 결정사항
configs/         # YAML 설정 파일
runs/            # 실험 로그 (runs/<timestamp>/)
```

---

## 🔴 테스트 요구사항 (필수)

> **모든 코드 변경에는 반드시 pytest 테스트가 포함되어야 합니다.**

### 규칙

1. **기능 변경 시 반드시 관련 pytest를 추가/수정해야 한다.**
2. **Acceptance Criteria(AC) 항목마다 최소 1개의 테스트 케이스가 있어야 한다.**
3. **테스트가 필요 없는 경우(문서만 변경 등), 커밋 메시지에 `NO_TESTS_NEEDED:` 사유를 명시해야 한다.**

### 테스트 컨벤션

```
tests/
├── test_ingest.py       # src/ingest/ 테스트
├── test_features.py     # src/features/ 테스트
├── test_models.py       # src/models/ 테스트
├── test_eval.py         # src/eval/ 테스트
├── test_api.py          # API 통합 테스트
└── conftest.py          # 공통 fixtures
```

- 파일명: `test_<module_name>.py`
- 함수명: `test_<behavior_description>`

### 테스트 대상

| 변경 유형 | 필요한 테스트 |
|----------|--------------|
| 새 함수/클래스 | 단위 테스트 |
| API 엔드포인트 | 통합 테스트 |
| 데이터 처리 로직 | 입출력 검증 테스트 |
| 에러 핸들링 | 예외 케이스 테스트 |

### CI 강제

- GitHub Actions에서 `src/` 코드 변경 시 `tests/` 변경이 없으면 **PR이 실패**한다.
- Branch Protection으로 강제되므로, 테스트 없이는 merge 불가.

---

## 코드 리뷰 기준

### 필수 체크 항목

1. **타입 힌트**
   - 모든 public 함수의 파라미터와 반환값에 타입 힌트 필수
   - `Optional`, `Union`, `list`, `dict` 등 적절히 사용

2. **Docstring**
   - 모든 public 함수/클래스에 docstring 작성
   - Google 스타일 docstring 사용

3. **설정 관리**
   - 구조화된 설정은 `dataclasses` 또는 `Pydantic` 사용
   - 하드코딩된 매직 넘버 금지

4. **에러 핸들링**
   - API 호출 시 재시도 로직 확인
   - 적절한 예외 처리 및 구조화된 로깅

5. **데이터 검증**
   - 입력 데이터 유효성 검사
   - NULL/NaN 값 처리 확인

### 성능 관련

1. **Pandas 최적화**
   - `iterrows()` 대신 벡터화 연산 사용
   - 불필요한 `copy()` 호출 피하기
   - 적절한 `dtype` 지정

2. **데이터베이스**
   - N+1 쿼리 문제 확인
   - 인덱스 활용 여부 검토
   - 배치 처리 권장

3. **GPU/메모리**
   - 학습 batch size 설정 가능하게
   - CPU fallback 코드 변경 없이 가능해야 함
   - 대용량 데이터 청크 처리

### 보안 체크

1. **API 키/시크릿**
   - 하드코딩된 API 키 절대 금지
   - 환경 변수 사용 (필요한 경우)

2. **SQL Injection**
   - SQLAlchemy ORM 또는 파라미터 바인딩 사용
   - Raw SQL 사용 시 주의

---

## ML/데이터 가이드라인

### 데이터 수집 (Ingestion)

- Raw API 응답은 `cache/nba_api/`에 JSON으로 캐싱 (gitignored)
- 결정론적 processed 데이터셋은 `data/processed/`에 저장
- nba_api 사용법: `.claude/skills/nba-api/SKILL.md` 참조

### 분할 전략 (필수)

> **Time-aware split 필수** — 미래 데이터 누수 방지

```python
# ✅ 올바른 예시: 시간 기반 분할
train = df[df['game_date'] < '2024-01-01']
val = df[(df['game_date'] >= '2024-01-01') & (df['game_date'] < '2024-03-01')]
test = df[df['game_date'] >= '2024-03-01']

# ❌ 잘못된 예시: 랜덤 분할
train, test = train_test_split(df, random_state=42)  # 시간 누수!
```

### 베이스라인 우선

복잡한 모델 제안 전에 반드시 베이스라인 먼저:
1. Elo 기반 예측
2. Logistic Regression
3. 이후 LightGBM, XGBoost, Neural Network

### 재현성

- random seed 설정 필수
- 모델 저장: `runs/<timestamp>/` 디렉토리
- 메트릭 로깅: 구조화된 형식으로 기록

---

## 디렉토리별 주의사항

### `src/ingest/`
- Rate limiting 준수 (nba_api: 기본 0.6초 간격)
- 429 에러 시 exponential backoff 적용
- 캐싱 로직 검토 (cache/nba_api/ 디렉토리)

### `src/features/`
- 피처 계산 시점 확인 (미래 데이터 사용 금지)
- 결측값 처리 전략 일관성
- 피처 이름 컨벤션 준수

### `src/models/`
- 모델 버전 관리
- 예측값 범위 검증 (0~1 확률)
- 앙상블 가중치 합 = 1 확인
- 학습 >10분 소요 시 사전 확인 필요

### `src/eval/`
- 캘리브레이션 메트릭 포함
- 시간대별 성능 분석

### `src/api/`
- FastAPI 엔드포인트 문서화
- 입력 검증 (Pydantic)
- 에러 응답 표준화

### `src/db/`
- 마이그레이션 롤백 가능 여부
- 외래키 제약조건 확인
- 인덱스 설계 검토

---

## 코드 스타일

```bash
# 포매터 (필수)
ruff format .

# 린터 (필수)
ruff check .

# 테스트
pytest -q
```

- **import 정렬**: ruff (isort 규칙 포함)
- **네이밍**: snake_case (함수/변수), PascalCase (클래스)
- **함수 크기**: 작게 유지, IO와 순수 변환 분리
- **로깅**: 구조화된 로그, `runs/<timestamp>/`에 메트릭 저장

---

## 커밋 메시지 컨벤션

```
<type>(<scope>): <subject>

feat: 새로운 기능
fix: 버그 수정
refactor: 리팩토링
docs: 문서 수정 (NO_TESTS_NEEDED: 문서만 변경)
test: 테스트 추가/수정
chore: 빌드/설정 변경
```

---

## 리뷰 우선순위

1. 🔴 **Critical**: 버그, 보안 취약점, 데이터 누수, 테스트 누락
2. 🟠 **Major**: 성능 이슈, 아키텍처 문제, time-aware split 미적용
3. 🟡 **Minor**: 코드 스타일, 가독성
4. 🟢 **Suggestion**: 개선 제안, 최적화 아이디어

---

## Non-negotiables (절대 금지)

1. **데이터셋 시맨틱 무단 변경 금지** — 레이블 정의 변경 시 `docs/`에 문서화 + 테스트 업데이트
2. **리팩토링과 기능 변경 혼합 금지** — 작고 테스트 가능한 커밋 유지
3. **파괴적 명령 금지** — `rm -rf`, `data/` 삭제 등은 명시적 요청 시에만
4. **장시간 학습 무단 실행 금지** — 10분 이상 소요 예상 시 사전 확인

---

## nba_api 참조

API 사용 시 아래 문서 확인 필수:
- `.claude/skills/nba-api/SKILL.md` (상세 사용법)
- `src/nba_api_client/client.py` (클라이언트 구현)

### 주요 기능

| 기능 | 메서드 | 비고 |
|------|--------|------|
| 일별 경기 | `get_games_for_date()` | ScoreboardV2 사용 |
| 시즌 스케줄 | `get_season_games()` | LeagueGameLog 사용 |
| 팀 로스터 | `get_team_roster()` | CommonTeamRoster 사용 |
| 선수 스탯 | `get_all_player_stats()` | LeagueLeaders 사용 |
| 순위 | `get_standings()` | LeagueStandingsV3 사용 |
| 부상 정보 | `InjuryClient.get_team_injuries()` | nbainjuries 패키지 (Java 필요) |
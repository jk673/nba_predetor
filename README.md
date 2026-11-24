# NBA Predictor 🏀

NBA 경기 데이터를 수집하고, 과거 경기 결과로 계산한 Elo 승률을 저장·조회하는 Python 프로젝트입니다.

현재 실행 가능한 예측 모델은 **Elo baseline (`elo_v1`)**입니다. 저장된 경기로 날짜별 예측 정확도를 평가하고, 프로토 배당으로 과거 수익을 검증할 수 있습니다. 부상·로스터 데이터는 수집할 수 있지만 현재 승률에는 반영하지 않습니다.

## Development workflow

Jira 없이 Git/GitHub와 pytest로 개발합니다. 브랜치·커밋·PR 제목에 이슈 키가 필요하지 않으며, 병합 시 외부 이슈 상태를 변경하지 않습니다. CI는 외부 API를 호출하는 통합 테스트를 제외하고 실행합니다.

## Setup

Python 3.12를 권장합니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp -n .env.example .env
```

`.env`의 `DATABASE_URL`은 기본적으로 로컬 SQLite 파일을 가리킵니다. ESPN 일정·결과 수집과 오프라인 평가는 API 키 없이 실행할 수 있습니다. `STATPAL_ACCESS_KEY`는 기존 StatPal 수집기에만 쓰입니다.

## Run

```bash
# 스키마 적용 (기존 Alembic 관리 DB 또는 새 DB)
python -m scripts.db.migrate upgrade

# ESPN에서 시즌 경기 결과와 앞으로 7일 일정을 수집합니다 (네트워크 사용).
python -m scripts.backfill_espn --days-ahead 7

# 이후 일상 갱신은 최근 7일과 앞으로 7일만 요청합니다.
python -m scripts.backfill_espn --days 7 --days-ahead 7

# 저장된 내일 경기 예측
python -m src.predict
# 특정 날짜: python -m src.predict --date YYYY-MM-DD

# 개발용 2023-24 시즌 데이터를 받아 같은 시즌의 Elo 정확도를 평가합니다.
python -m scripts.backfill_espn --start-date 2023-10-01 --end-date 2024-06-30
python -m scripts.eval_elo --seasons 2023

# 저장된 예측, 데이터 갱신 시각과 최근 평가 보고서를 조회합니다.
streamlit run dashboard/app.py
```

프로토 배당이 필요한 작업은 별도로 실행합니다. 기존 데이터가 있으면 마지막 두 명령만으로 점검과 수익 검증을 실행할 수 있습니다. [프로토 수집 안내](docs/data_sources/betman.md)

```bash
python -m scripts.backfill_proto --year-from 2014   # 과거 회차: 여러 시간 걸리며, 중단 후 다시 실행하면 이어서 받습니다.
make evening                                        # 오늘 회차 배당을 22:00(KST)까지 15분마다 저장
python -m scripts.proto_coverage                    # 시즌별로 배당이 모인 정도와 결과 일치 여부
python -m scripts.eval_profit                       # 과거 배당으로 걸었다면 얼마를 벌거나 잃었을지 (판정용 시즌 제외)
```

과거 수익 검증에는 배당과 같은 기간의 경기 결과가 필요합니다. 새 DB에서 기존 기준값을 재현하려면 ESPN 수집 시 `--start-date 2013-10-01`을 지정해 2013-14 시즌부터 채우세요. [검증 조건과 기준값](docs/evaluation/profit_validation.md)

예측은 DB의 일정과 결과를 사용합니다. 일정이 없으면 수집 안내와 함께 종료 코드 1을 반환합니다. 완료된 경기는 일반 예측 실행에서 제외합니다.

각 예측은 해당 시즌을 초기 Elo부터 다시 계산합니다. 경기 날짜보다 앞선 완료 경기만 날짜·경기 ID 순서대로 반영하며, 동점 또는 점수가 없는 결과는 제외합니다. 같은 날 결과는 사용하지 않습니다. 이 방식은 재실행 시 Elo를 중복 갱신하지 않고 수정된 경기 결과도 반영합니다. 시즌 간 레이팅 이월은 현재 baseline에 적용하지 않습니다.

예측은 경기·모델별 한 건을 갱신 저장합니다. `home_win_prob_ml`은 기존 화면과의 호환 필드로 현재 Elo 확률과 동일합니다. 최근 성적·상대전적·휴식 피처는 함께 저장하지만 승률을 보정하지 않습니다. 휴식일은 경기 사이의 온전한 휴식 날짜 수이며 전날 경기했다면 0입니다.

과거 결과가 없으면 초기 레이팅 기반 확률을 저장하고 경고합니다. 이 확률은 팀별 실력을 학습한 결과가 아닙니다. DB에 기록된 경기 날짜를 기준으로 계산하며 경기 시각·시간대 기반 예측은 지원하지 않습니다.

## Structure

| 경로 | 역할 |
|---|---|
| `src/espn/` | 경기 일정·결과 수집 |
| `src/statpal/` | 기존 StatPal 수집기 |
| `scripts/` | 일정·순위·선수·부상 수집과 검증 CLI |
| `src/db/` | SQLAlchemy 모델·Repository·검증 |
| `alembic/` | DB 스키마 마이그레이션 |
| `src/betman/` | 배트맨 프로토 승부식 NBA 승패 배당 수집·저장·점검 |
| `src/elo/` | Elo 계산과 과거 경기 재생 |
| `src/features/` | 경기 컨텍스트 피처 |
| `src/predict/` | 오프라인 Elo 예측 CLI |
| `src/eval/` | 날짜별 Elo 백테스트와 정확도 지표 |
| `src/betting/` | 구매 시각의 배당과 확률로 과거 수익 검증 |
| `dashboard/` | Streamlit 조회 화면 |
| `tests/` | 단위·DB 통합·CLI 테스트 |

## Configuration

활성 설정은 환경변수입니다: `STATPAL_ACCESS_KEY`, `STATPAL_BASE_URL`, `DATABASE_URL`, `ELO_INITIAL_RATING`, `ELO_K_FACTOR`. `configs/default.yaml`은 향후 모델 설정 참고 파일이며 현재 예측 CLI가 읽지 않습니다.

## Data Validation

The system includes comprehensive data validation to ensure data quality and integrity.

### Automatic Validation (Post-Collection)

The legacy StatPal collector runs validation after collection. For ESPN data, use the standalone validation command below.

```bash
# Collect with validation (default)
python -m scripts.collect_daily --days 7

# Skip validation
python -m scripts.collect_daily --days 7 --skip-validation

# Notify on validation issues
python -m scripts.collect_daily --days 7 --notify-on-failure
```

### Manual Validation

Run validation independently with the CLI tool:

```bash
# Validate last 7 days (default)
python -m scripts.validate_data

# Validate specific number of days
python -m scripts.validate_data --days 14

# Validate specific date range
python -m scripts.validate_data --start-date 2025-11-01 --end-date 2025-11-15

# Output results as JSON
python -m scripts.validate_data --output-json

# Send notification if issues found
python -m scripts.validate_data --send-notification
```

### Validation Checks

The validator performs 5 checks:

1. **Duplicate Detection** (CRITICAL): Finds duplicate `game_id` entries
2. **Missing Games** (WARNING): Identifies dates with unusual game counts
3. **Score Completeness** (WARNING): Finds finished games with missing scores
4. **FK Integrity** (CRITICAL): Validates team_id foreign key references
5. **Date Coverage** (INFO): Reports date range coverage statistics

### Programmatic Usage

```python
from src.db.validation import DataValidator
from src.db.repository import DatabaseRepository
from datetime import date

repo = DatabaseRepository()
validator = DataValidator(repo=repo)

# Run all checks
report = validator.validate_all(
    start_date=date(2025, 11, 1),
    end_date=date(2025, 11, 15)
)

# Check results
if report.has_critical_issues():
    print("Critical issues found!")
    for issue in report.issues:
        print(f"  {issue.check_name}: {issue.message}")

# Get JSON report
print(report.to_dict())
```

## Tests

```bash
pytest -q -m "not integration"
# API 키를 준비한 경우에만 명시적으로 실행
pytest -q -m integration
```

CI는 pytest를 실행하고 코드 변경 시 테스트 변경을 확인합니다. 대시보드는 실행 디렉터리의 `runs/`에서 최신 Elo 정확도 보고서와 프로토 수익 보고서를 각각 읽습니다.

# NBA Predictor — Quick Start

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp -n .env.example .env
python -m scripts.db.migrate upgrade
python -m scripts.backfill_espn --days-ahead 7  # ESPN에서 일정·결과 수집
python -m scripts.backfill_espn --start-date 2023-10-01 --end-date 2024-06-30
python -m scripts.eval_elo --seasons 2023
python -m src.predict
streamlit run dashboard/app.py
```

특정 날짜 예측: `python -m src.predict --date YYYY-MM-DD`.
예측은 저장된 일정과 해당 날짜 이전 경기 결과를 사용하며 API를 호출하지 않습니다.
현재 모델은 Elo baseline이며 ML 보정은 구현되지 않았습니다.

개발은 Jira 없이 Git/GitHub에서 진행합니다. 테스트: `pytest -q -m "not integration"`.

## Data Validation

### Validate Data Quality

```bash
# Validate last 7 days (default)
python -m scripts.validate_data

# Validate specific date
python -m scripts.validate_data --date 2025-11-15

# Validate specific number of days
python -m scripts.validate_data --days 14

# Validate date range
python -m scripts.validate_data --start-date 2025-11-01 --end-date 2025-11-15

# Output results as JSON
python -m scripts.validate_data --output-json

# Send notification if issues found
python -m scripts.validate_data --send-notification
```

### Fix Duplicate Records

```bash
# Check for duplicates (dry-run, shows what would be removed)
python -m scripts.validate_data --fix-duplicates

# Actually remove duplicates
python -m scripts.validate_data --fix-duplicates --no-dry-run
```

### Validation Checks

| Check | Severity | Description |
|-------|----------|-------------|
| Duplicate Games | CRITICAL | Finds duplicate game_id entries |
| Data Completeness | WARNING | Detects >20% deviation from expected game counts |
| Score Completeness | WARNING | Finds finished games with missing scores |
| FK Integrity | CRITICAL | Validates team_id foreign key references |
| Date Coverage | INFO | Reports date range coverage statistics |

### Programmatic Usage

```python
from src.db.validation import DataValidator
from src.db.repository import DatabaseRepository
from datetime import date

repo = DatabaseRepository()
validator = DataValidator(repo=repo)

report = validator.validate_all(
    start_date=date(2025, 11, 1),
    end_date=date(2025, 11, 15)
)

if report.has_critical_issues():
    print("Critical issues found!")
```

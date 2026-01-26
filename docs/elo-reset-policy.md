# Elo 시즌 리셋 정책

> 이 문서는 NBA 시즌 간 Elo 레이팅 초기화 정책을 설명합니다.

---

## 개요

NBA 시즌은 매년 10월에 시작됩니다. 새 시즌이 시작될 때, 이전 시즌의 Elo 레이팅을 완전히 유지하거나 완전히 리셋하는 대신 **부분 회귀(regression to mean)** 방식을 적용합니다.

### 왜 Carry-over를 사용하는가?

1. **연속성**: 이전 시즌의 팀 실력은 새 시즌에도 어느 정도 유지됨
2. **불확실성 반영**: 로스터 변경, 코치 교체 등으로 인한 변화 가능성
3. **수렴 속도**: 새 시즌 초반에 더 빠르게 정확한 레이팅에 수렴

---

## Carry-over 공식

```
new_elo = prev_elo × 0.75 + 1500 × 0.25
```

또는 동등하게:

```
new_elo = 1500 + (prev_elo - 1500) × 0.75
```

### 파라미터

| 파라미터 | 값 | 설명 |
|---------|-----|------|
| `CARRYOVER_WEIGHT` | 0.75 | 이전 시즌 레이팅 유지 비율 |
| `DEFAULT_ELO` | 1500.0 | 기본/평균 Elo 레이팅 |

### 예시

| 이전 시즌 Elo | 새 시즌 Elo | 변화 |
|--------------|-------------|------|
| 1700 (강팀) | 1650 | -50 |
| 1600 | 1575 | -25 |
| 1500 (평균) | 1500 | 0 |
| 1400 | 1425 | +25 |
| 1300 (약팀) | 1350 | +50 |

> 강팀은 평균 쪽으로 하락하고, 약팀은 평균 쪽으로 상승합니다.

---

## 데이터베이스 구조

### team_elo 테이블

시즌별 팀의 **현재(최신)** Elo 레이팅을 저장합니다.

```sql
CREATE TABLE team_elo (
    id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL REFERENCES teams(id),
    season INTEGER NOT NULL,
    elo_rating FLOAT NOT NULL DEFAULT 1500.0,
    updated_at DATETIME,
    created_at DATETIME,
    UNIQUE (team_id, season)
);
```

### elo_ratings 테이블

경기별 Elo 레이팅 **히스토리**를 저장합니다 (append-only).

```sql
CREATE TABLE elo_ratings (
    id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL REFERENCES teams(id),
    rating FLOAT NOT NULL,
    season INTEGER NOT NULL,
    game_id INTEGER REFERENCES games(id),
    calculated_at DATETIME,
    created_at DATETIME
);
```

### 두 테이블의 역할

| 테이블 | 용도 | 쿼리 패턴 |
|-------|------|----------|
| `team_elo` | 현재 레이팅 조회 | `WHERE team_id=? AND season=?` |
| `elo_ratings` | 히스토리/디버깅 | 시계열 분석, 백테스팅 |

---

## CLI 사용법

### 기본 명령어

```bash
# 현재 시즌 초기화 (carry-over 적용)
python -m scripts.init_elo

# 특정 시즌 초기화
python -m scripts.init_elo --season 2024
```

### 옵션

| 옵션 | 설명 |
|------|------|
| `--season YEAR` | 초기화할 시즌 연도 (기본: 현재 시즌) |
| `--no-carryover` | carry-over 없이 모든 팀 1500으로 초기화 |
| `--force-reset` | 기존 데이터 덮어쓰기 |
| `--dry-run` | 변경 없이 미리보기만 |
| `--json-output` | JSON 형식으로 결과 출력 |
| `--verbose`, `-v` | 상세 로그 출력 |

### 사용 예시

```bash
# 2024-25 시즌 초기화 (carry-over 적용)
python -m scripts.init_elo --season 2024

# carry-over 없이 모든 팀 1500으로 시작
python -m scripts.init_elo --season 2024 --no-carryover

# 기존 데이터 강제 덮어쓰기
python -m scripts.init_elo --season 2024 --force-reset

# 변경 사항 미리보기
python -m scripts.init_elo --season 2024 --dry-run --verbose

# CI/CD용 JSON 출력
python -m scripts.init_elo --season 2024 --json-output
```

### 출력 예시

```
============================================================
NBA ELO INITIALIZATION
Timestamp: 2026-01-26T14:00:00.000000
Season: 2024-25 (2024)
Mode: Carry-over
============================================================
...
============================================================
INITIALIZATION SUMMARY
============================================================
Season: 2024-25
Teams initialized:       30
  - With carry-over:     28
  - With default (1500): 2
============================================================
Initialization completed successfully
```

---

## 프로그래매틱 사용

### EloInitializer 클래스

```python
from src.db.repository import DatabaseRepository
from src.elo.initializer import EloInitializer

repo = DatabaseRepository()
session = repo.get_session()

initializer = EloInitializer(
    session=session,
    default_elo=1500.0,
    carryover_weight=0.75,
)

result = initializer.initialize_season(
    season=2024,
    use_carryover=True,
    force_reset=False,
    dry_run=False,
)

print(f"Initialized {result.teams_initialized} teams")
print(f"  - Carryover: {result.teams_with_carryover}")
print(f"  - Default: {result.teams_with_default}")
```

### EloEngine.reset_season_ratings()

```python
from src.elo.engine import EloEngine

engine = EloEngine()
ratings = engine.reset_season_ratings(
    season=2024,
    carry_over_pct=0.75,
    force_reset=False,
)

# ratings: {team_id: new_rating, ...}
```

---

## 자동화 고려사항

### GitHub Actions 워크플로우

```yaml
name: Season Elo Initialization

on:
  # 매년 10월 1일 실행 (시즌 시작 전)
  schedule:
    - cron: '0 0 1 10 *'
  # 수동 트리거
  workflow_dispatch:
    inputs:
      season:
        description: 'Season year (e.g., 2024)'
        required: true
      force_reset:
        description: 'Force reset existing data'
        type: boolean
        default: false

jobs:
  init-elo:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Initialize Elo ratings
        run: |
          python -m scripts.init_elo \
            --season ${{ github.event.inputs.season || '2024' }} \
            ${{ github.event.inputs.force_reset == 'true' && '--force-reset' || '' }} \
            --json-output
```

### 주의사항

1. **타이밍**: 시즌 시작 전(보통 10월 초)에 실행
2. **중복 실행**: `--force-reset` 없이는 기존 데이터를 덮어쓰지 않음
3. **검증**: 초기화 후 30개 팀 데이터 확인 필요
4. **백업**: 프로덕션에서는 초기화 전 DB 백업 권장

---

## FAQ

### Q: carry-over 비율 0.75는 어떻게 정해졌나요?

FiveThirtyEight의 NBA Elo 모델과 학술 연구에서 일반적으로 사용되는 값입니다. 0.7~0.8 범위가 NBA에 적합한 것으로 알려져 있습니다.

### Q: 새로운 팀(확장 팀)은 어떻게 처리되나요?

이전 시즌 데이터가 없는 팀은 자동으로 기본 Elo(1500)로 초기화됩니다.

### Q: 시즌 중간에 초기화하면 어떻게 되나요?

`--force-reset` 없이는 기존 레이팅이 유지됩니다. 강제 리셋 시 해당 시즌의 모든 경기 결과 반영이 초기화됩니다.

### Q: elo_ratings 테이블과 team_elo 테이블 중 어느 것을 쿼리해야 하나요?

- **현재 레이팅 조회**: `team_elo` (빠르고 단순)
- **히스토리 분석**: `elo_ratings` (전체 기록)

---

## 관련 파일

| 파일 | 설명 |
|------|------|
| `src/elo/initializer.py` | EloInitializer 클래스 |
| `src/elo/engine.py` | EloEngine (레이팅 계산/업데이트) |
| `src/db/schema.py` | TeamEloRecord 모델 |
| `scripts/init_elo.py` | CLI 스크립트 |
| `alembic/versions/4b740f97ed1d_*.py` | team_elo 테이블 마이그레이션 |

---

## 변경 이력

| 날짜 | 변경 내용 |
|------|----------|
| 2026-01-26 | 초기 문서 작성 (NBA11-16) |

# 테스트 실행 가이드

## 개요

이 문서는 NBA11-15 검증 로직 테스트를 실행하는 구체적인 방법을 설명합니다.

## 테스트 실행 명령어

### 1. 전체 테스트 실행

```bash
# 모든 검증 관련 테스트 실행
pytest tests/validation/ -v

# 커버리지와 함께 실행
pytest tests/validation/ -v --cov=src/validation --cov-report=html
```

### 2. 특정 Phase별 실행

```bash
# Phase 1: 쿼리 테스트만
pytest tests/validation/test_validation_queries.py -v

# Phase 2: 리포트 생성 테스트만
pytest tests/validation/test_report_generator.py -v

# Phase 3: 알림 로직 테스트만
pytest tests/validation/test_alert_manager.py -v

# Phase 4: 통합 테스트만
pytest tests/test_validation_integration.py -v
```

### 3. 특정 테스트 케이스만 실행

```bash
# 특정 테스트 함수만 실행
pytest tests/validation/test_validation_queries.py::test_detect_duplicate_match_ids -v

# 패턴 매칭으로 실행
pytest tests/validation/ -k "duplicate" -v
```

### 4. 마커를 사용한 실행

```bash
# 통합 테스트 제외 (빠른 테스트)
pytest tests/validation/ -m "not integration" -v

# 통합 테스트만 실행
pytest tests/validation/ -m "integration" -v
```

## 테스트 작성 순서 (TDD 방식)

### Step 1: Phase 1 쿼리 테스트 작성 및 구현

1. **테스트 파일 생성**: `tests/validation/test_validation_queries.py`
2. **첫 번째 테스트 작성**: `test_no_duplicate_match_ids`
3. **테스트 실행 (실패 확인)**
4. **구현**: `src/validation/queries.py`의 `check_duplicate_match_ids()` 함수
5. **테스트 실행 (통과 확인)**
6. **리팩토링**
7. **나머지 테스트 반복**

```bash
# 단계별 실행 예시
pytest tests/validation/test_validation_queries.py::test_no_duplicate_match_ids -v
# 실패 확인 → 구현 → 다시 실행 → 통과 확인
```

### Step 2: Phase 2 리포트 생성 테스트

1. **테스트 파일 생성**: `tests/validation/test_report_generator.py`
2. **TDD 사이클 반복**

### Step 3: Phase 3 알림 로직 테스트

1. **테스트 파일 생성**: `tests/validation/test_alert_manager.py`
2. **Mock 객체 활용**

### Step 4: Phase 4 통합 테스트

1. **테스트 파일 생성**: `tests/test_validation_integration.py`
2. **전체 워크플로우 검증**

## 예상 테스트 결과

### Phase 1 완료 시
```
tests/validation/test_validation_queries.py::test_no_duplicate_match_ids PASSED
tests/validation/test_validation_queries.py::test_detect_duplicate_match_ids PASSED
tests/validation/test_validation_queries.py::test_multiple_duplicate_match_ids PASSED
tests/validation/test_validation_queries.py::test_all_games_collected PASSED
tests/validation/test_validation_queries.py::test_missing_games_detected PASSED
tests/validation/test_validation_queries.py::test_extra_games_collected PASSED
tests/validation/test_validation_queries.py::test_missing_required_fields PASSED
tests/validation/test_validation_queries.py::test_invalid_data_types PASSED

8 passed in 0.5s
```

### 전체 완료 시
```
tests/validation/test_validation_queries.py ........           [ 30%]
tests/validation/test_report_generator.py .....                [ 50%]
tests/validation/test_alert_manager.py ......                  [ 72%]
tests/test_validation_integration.py ......                    [100%]

27 passed in 2.3s

---------- coverage: platform linux, python 3.12.0 -----------
Name                                    Stmts   Miss  Cover
-----------------------------------------------------------
src/validation/queries.py                 120      6    95%
src/validation/report_generator.py         80      8    90%
src/validation/alert_manager.py            60      5    92%
src/validation/main_validator.py           45      2    96%
-----------------------------------------------------------
TOTAL                                     305     21    93%
```

## CI/CD 통합

### GitHub Actions에서 실행

```yaml
# .github/workflows/validation-tests.yml
name: Validation Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.12'
      
      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          pip install pytest pytest-cov
      
      - name: Run validation tests
        run: |
          pytest tests/validation/ -v --cov=src/validation --cov-report=xml
      
      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          file: ./coverage.xml
```

## 디버깅 팁

### 1. 상세 출력으로 실행
```bash
pytest tests/validation/ -vv -s
```

### 2. 특정 테스트 실패 시 디버깅
```bash
# 실패한 테스트만 재실행
pytest --lf -v

# 첫 번째 실패 시 중단
pytest -x -v
```

### 3. pdb 디버거 사용
```bash
pytest tests/validation/ --pdb
```

### 4. 로그 출력 확인
```bash
pytest tests/validation/ --log-cli-level=DEBUG
```

## 문제 해결

### 문제: "ModuleNotFoundError: No module named 'src'"
**해결**: pytest.ini 설정 확인
```ini
[pytest]
pythonpath = src
```

### 문제: 픽스처를 찾을 수 없음
**해결**: conftest.py 위치 확인 및 import 확인

### 문제: 데이터베이스 관련 에러
**해결**: in-memory SQLite 사용 확인
```python
@pytest.fixture
def db_repo():
    return DatabaseRepository(database_url="sqlite:///:memory:")
```

## 성능 최적화

### 1. 병렬 실행
```bash
# pytest-xdist 설치 후
pytest tests/validation/ -n auto
```

### 2. 캐시 활용
```bash
# 변경된 테스트만 실행
pytest --cache-clear
pytest --lf  # last failed
pytest --ff  # failed first
```

## 다음 단계

1. ✅ 테스트 계획 검토
2. 🔨 `tests/validation/test_validation_queries.py` 파일 생성
3. 🔨 첫 번째 테스트 작성 및 구현
4. 🔨 단계별로 TDD 진행
5. ✅ 모든 테스트 통과 확인
6. 📝 PLAN.md의 체크리스트 업데이트

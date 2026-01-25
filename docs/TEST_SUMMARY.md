# NBA11-15 테스트 전략 요약

## 📋 문서 구조

본 테스트 계획은 3개의 문서로 구성되어 있습니다:

1. **TEST_PLAN.md** - 전체 테스트 전략 및 구조
2. **TEST_CASES_DETAILED.md** - 상세 테스트 케이스 및 코드 예시
3. **TEST_EXECUTION_GUIDE.md** - 테스트 실행 방법 및 명령어

---

## 🎯 핵심 테스트 목표

### 1. 중복 데이터 탐지 (Duplicate Detection)
- ✅ 중복 `match_id` 0건 보장
- ✅ 중복 발생 시 정확한 탐지 및 상세 정보 제공

### 2. 누락 데이터 탐지 (Missing Data Detection)
- ✅ 예상 경기 수와 실제 수집 수 비교
- ✅ 90% 미만 수집 시 알림 발송

### 3. 데이터 완전성 검증 (Data Completeness)
- ✅ 필수 필드 누락 탐지
- ✅ 데이터 타입 및 범위 검증

### 4. 자동화 (Automation)
- ✅ 일별 수집 후 자동 검증 실행
- ✅ 이상 발견 시 자동 알림 발송

---

## 📊 테스트 구조

```
테스트 레벨
│
├── Phase 1: Unit Tests (단위 테스트)
│   ├── 검증 쿼리 테스트 (queries.py)
│   │   ├── 중복 match_id 검출 (3개 테스트)
│   │   ├── 예상 vs 실제 경기 수 비교 (3개 테스트)
│   │   └── 데이터 완전성 검증 (2개 테스트)
│   │
│   ├── 리포트 생성 테스트 (report_generator.py)
│   │   ├── PASS 리포트 생성 (1개)
│   │   ├── FAIL 리포트 생성 (2개)
│   │   └── 파일 저장 (2개)
│   │
│   └── 알림 로직 테스트 (alert_manager.py)
│       ├── 임계치 확인 (3개)
│       ├── 메시지 포맷 (2개)
│       └── 알림 발송 Mock (1개)
│
└── Phase 2: Integration Tests (통합 테스트)
    ├── 전체 검증 워크플로우 (2개)
    └── 일별 수집 통합 (1개)

총 테스트 케이스: 27개
```

---

## 🔧 구현할 함수 목록

### src/validation/queries.py
```python
def check_duplicate_match_ids(db_repo, date: str) -> List[Dict]
def compare_expected_vs_actual_games(db_repo, date: str, expected_count: int) -> Dict
def check_data_completeness(db_repo, date: str) -> List[Dict]
def check_data_validity(db_repo, date: str) -> List[Dict]
```

### src/validation/report_generator.py
```python
def generate_validation_report(validation_results: Dict, date: str) -> Dict
def save_report_to_file(report: Dict, file_path: str) -> None
```

### src/validation/alert_manager.py
```python
def should_send_alert(validation_report: Dict, config: Dict) -> bool
def format_alert_message(validation_report: Dict) -> str
def send_alert(message: str, channels: List[str], recipients: List[str]) -> None
```

### src/validation/main_validator.py
```python
def run_validation_pipeline(db_repo, date: str, expected_games: int) -> Dict
```

---

## 📝 테스트 작성 예시

### 간단한 예시: 중복 탐지 테스트

```python
def test_detect_duplicate_match_ids(db_repo):
    """중복 match_id 정확히 탐지"""
    # Arrange: 중복 데이터 준비
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    # 동일한 match_id로 2개 경기 생성
    for i in [1, 2]:
        db_repo.upsert_game({
            "game_id": 1000 + i,
            "match_id": "duplicate_match",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    # Act: 중복 검사 실행
    from src.validation.queries import check_duplicate_match_ids
    duplicates = check_duplicate_match_ids(db_repo, date="2024-01-15")
    
    # Assert: 중복 1건 탐지
    assert len(duplicates) == 1
    assert duplicates[0]["match_id"] == "duplicate_match"
    assert duplicates[0]["count"] == 2
```

---

## 🚀 구현 순서 (TDD 방식)

### Week 1: Phase 1 - 쿼리 테스트 (NBA11-105)
1. ✅ `test_validation_queries.py` 파일 생성
2. ✅ 중복 탐지 테스트 3개 작성
3. 🔨 `queries.py`의 `check_duplicate_match_ids()` 구현
4. ✅ 테스트 통과 확인
5. ✅ 경기 수 비교 테스트 3개 작성
6. 🔨 `compare_expected_vs_actual_games()` 구현
7. ✅ 완전성 검증 테스트 2개 작성
8. 🔨 `check_data_completeness()`, `check_data_validity()` 구현

### Week 2: Phase 2-3 - 리포트 & 알림 (NBA11-106, NBA11-107)
9. ✅ `test_report_generator.py` 파일 생성
10. ✅ 리포트 생성 테스트 5개 작성
11. 🔨 `report_generator.py` 구현
12. ✅ `test_alert_manager.py` 파일 생성
13. ✅ 알림 로직 테스트 6개 작성
14. 🔨 `alert_manager.py` 구현

### Week 3: Phase 4 - 통합 & 배포
15. ✅ `test_validation_integration.py` 파일 생성
16. ✅ 통합 테스트 3개 작성
17. 🔨 `main_validator.py` 구현
18. 🔨 `daily_automated_collection.py` 수정 (검증 통합)
19. ✅ 전체 테스트 실행 및 통과 확인
20. 📝 문서화 완료

---

## 📊 예상 커버리지

| 파일 | 목표 커버리지 | 예상 테스트 수 |
|------|--------------|---------------|
| queries.py | 95% | 8 |
| report_generator.py | 90% | 5 |
| alert_manager.py | 90% | 6 |
| main_validator.py | 95% | 3 |
| **전체** | **93%+** | **27** |

---

## 🎯 Acceptance Criteria 달성 방법

### AC 1: 일별 수집 후 검증 쿼리 자동 실행
**달성 방법**: 
- `daily_automated_collection.py`에 `run_validation_pipeline()` 호출 추가
- **테스트**: `test_validation_with_daily_collection`

### AC 2: 중복 match_id 0건 확인
**달성 방법**: 
- `check_duplicate_match_ids()` 함수 구현
- **테스트**: `test_no_duplicate_match_ids`, `test_detect_duplicate_match_ids`

### AC 3: 예상 경기 수 vs 실제 수집 수 비교
**달성 방법**: 
- `compare_expected_vs_actual_games()` 함수 구현
- **테스트**: `test_all_games_collected`, `test_missing_games_detected`

### AC 4: 이상 시 알림 발송
**달성 방법**: 
- `alert_manager.py`의 `send_alert()` 구현
- **테스트**: `test_alert_when_duplicates_found`, `test_send_alert_with_mock`

### AC 5: 모든 테스트 만족
**달성 방법**: 
- 27개 테스트 모두 작성 및 통과
- **실행**: `pytest tests/validation/ -v --cov=src/validation`

---

## 💡 핵심 포인트

### 1. TDD (Test-Driven Development) 방식
- ✅ 테스트를 먼저 작성
- ❌ 실패 확인
- 🔨 최소한의 코드로 구현
- ✅ 테스트 통과
- ♻️ 리팩토링

### 2. 테스트 독립성
- 각 테스트는 독립적으로 실행 가능
- in-memory SQLite 사용으로 빠른 실행
- Fixture를 활용한 테스트 데이터 준비

### 3. Mock 활용
- 외부 서비스(이메일, Slack) 호출은 Mock으로 대체
- 실제 알림 발송 없이 로직 검증

### 4. 명확한 검증
- Given-When-Then 패턴 사용
- Assert 문에서 구체적인 값 검증

---

## 📚 참고 문서

- **PLAN.md**: 전체 구현 계획
- **TEST_PLAN.md**: 상위 레벨 테스트 전략
- **TEST_CASES_DETAILED.md**: 구체적인 테스트 코드
- **TEST_EXECUTION_GUIDE.md**: 실행 방법 및 명령어

---

## 🔄 다음 액션

1. **검토 및 피드백**: 테스트 계획 검토 및 수정
2. **환경 설정**: pytest, pytest-cov 설치
3. **TDD 시작**: Phase 1부터 순차적으로 구현
4. **지속적 통합**: CI/CD에 테스트 통합
5. **문서화**: 구현 과정 및 결과 기록

---

## ✅ 체크리스트

- [x] 테스트 전략 문서 작성
- [x] 상세 테스트 케이스 정의
- [x] 테스트 실행 가이드 작성
- [ ] 테스트 환경 설정
- [ ] Phase 1 테스트 작성 및 구현
- [ ] Phase 2-3 테스트 작성 및 구현
- [ ] Phase 4 통합 테스트
- [ ] 전체 테스트 통과 확인
- [ ] CI/CD 통합
- [ ] PLAN.md 업데이트

---

## 📞 질문이 있으신가요?

구현 중 질문이나 문제가 발생하면:
1. TEST_CASES_DETAILED.md에서 구체적인 코드 예시 참고
2. TEST_EXECUTION_GUIDE.md에서 실행 방법 확인
3. conftest.py에 정의된 fixture 활용

**Happy Testing! 🧪**

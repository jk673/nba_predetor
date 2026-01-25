# NBA11-15 테스트 계획

## 📋 개요

이 문서는 NBA11-15 (Duplicate/Missing Data Check Logic) 구현을 위한 상세 테스트 계획을 정의합니다.

## 🎯 테스트 목표

1. **데이터 무결성 검증**: 중복 데이터 및 누락 데이터를 정확히 탐지
2. **자동화**: 일별 수집 후 자동으로 검증 실행
3. **신뢰성**: 알림 시스템이 정확하게 작동
4. **성능**: 대량 데이터에서도 빠른 검증 수행

## 📊 테스트 레벨 구조

### Level 1: Unit Tests (단위 테스트)
- 개별 함수/메서드의 정확성 검증
- Mock 데이터 사용
- 빠른 실행 속도

### Level 2: Integration Tests (통합 테스트)
- 여러 컴포넌트 간 상호작용 검증
- 실제 DB 사용 (in-memory SQLite)
- 전체 워크플로우 테스트

### Level 3: End-to-End Tests (E2E 테스트)
- 실제 시나리오 시뮬레이션
- 전체 파이프라인 검증

---

## 🧪 Phase 1: 검증 쿼리 테스트 (queries.py)

### 테스트 파일: `tests/validation/test_validation_queries.py`

### 1.1 중복 match_id 검출 테스트

#### Test Case 1.1.1: 중복이 없는 정상 케이스
```python
def test_no_duplicate_match_ids(db_repo):
    """중복이 없을 때 빈 결과 반환"""
    # Given: 고유한 match_id를 가진 경기 데이터
    # When: 중복 검사 실행
    # Then: 중복 0건 반환
```

#### Test Case 1.1.2: 중복이 있는 비정상 케이스
```python
def test_detect_duplicate_match_ids(db_repo):
    """중복 match_id 정확히 탐지"""
    # Given: 동일한 match_id를 가진 경기 데이터 2건
    # When: 중복 검사 실행
    # Then: 중복 1건 반환, 상세 정보 포함
```

#### Test Case 1.1.3: 여러 중복 케이스
```python
def test_multiple_duplicate_match_ids(db_repo):
    """여러 개의 중복 match_id 모두 탐지"""
    # Given: 3개의 서로 다른 match_id가 각각 2번씩 중복
    # When: 중복 검사 실행
    # Then: 중복 3건 반환
```

### 1.2 예상 vs 실제 경기 수 비교 테스트

#### Test Case 1.2.1: 모든 경기가 수집된 경우
```python
def test_all_games_collected(db_repo):
    """예상 경기 수와 실제 수집 수가 일치"""
    # Given: 10경기 예상, 10경기 수집
    # When: 비교 실행
    # Then: 일치율 100%, 누락 0건
```

#### Test Case 1.2.2: 일부 경기가 누락된 경우
```python
def test_missing_games_detected(db_repo):
    """누락된 경기 탐지"""
    # Given: 10경기 예상, 7경기만 수집
    # When: 비교 실행
    # Then: 일치율 70%, 누락 3건, 누락 경기 목록 반환
```

#### Test Case 1.2.3: 예상보다 많은 경기가 수집된 경우
```python
def test_extra_games_collected(db_repo):
    """예상보다 많은 경기 수집 시 탐지"""
    # Given: 10경기 예상, 12경기 수집
    # When: 비교 실행
    # Then: 일치율 120%, 초과 2건
```

### 1.3 데이터 완전성 검증 테스트

#### Test Case 1.3.1: 필수 필드 누락 검사
```python
def test_missing_required_fields(db_repo):
    """필수 필드가 NULL인 경우 탐지"""
    # Given: home_team_score가 NULL인 경기
    # When: 완전성 검사 실행
    # Then: 누락 필드 1건 탐지
```

#### Test Case 1.3.2: 데이터 타입 검증
```python
def test_invalid_data_types(db_repo):
    """잘못된 데이터 타입 탐지"""
    # Given: 점수가 음수인 경기
    # When: 타입 검사 실행
    # Then: 이상 데이터 탐지
```

---

## 🧪 Phase 2: 리포트 생성 테스트 (report_generator.py)

### 테스트 파일: `tests/validation/test_report_generator.py`

### 2.1 리포트 생성 테스트

#### Test Case 2.1.1: 정상 케이스 리포트
```python
def test_generate_pass_report():
    """모든 검증 통과 시 PASS 리포트 생성"""
    # Given: 모든 검증 결과가 정상
    # When: 리포트 생성
    # Then: status="PASS", 모든 checks 통과
```

#### Test Case 2.1.2: 실패 케이스 리포트
```python
def test_generate_fail_report():
    """검증 실패 시 FAIL 리포트 생성"""
    # Given: 중복 1건, 누락 2건
    # When: 리포트 생성
    # Then: status="FAIL", 상세 정보 포함
```

### 2.2 리포트 포맷 테스트

#### Test Case 2.2.1: JSON 포맷
```python
def test_report_json_format():
    """JSON 포맷 검증"""
    # Given: 검증 결과
    # When: JSON 리포트 생성
    # Then: 유효한 JSON, 필수 필드 포함
```

#### Test Case 2.2.2: 리포트 저장
```python
def test_save_report_to_file():
    """리포트 파일 저장"""
    # Given: 생성된 리포트
    # When: 파일 저장
    # Then: 파일 생성 확인, 내용 검증
```

---

## 🧪 Phase 3: 알림 로직 테스트 (alert_manager.py)

### 테스트 파일: `tests/validation/test_alert_manager.py`

### 3.1 임계치 확인 테스트

#### Test Case 3.1.1: 임계치 미만 (알림 불필요)
```python
def test_below_threshold_no_alert():
    """임계치 미만 시 알림 미발송"""
    # Given: 중복 0건 (threshold=0)
    # When: 임계치 확인
    # Then: 알림 필요 없음
```

#### Test Case 3.1.2: 임계치 초과 (알림 필요)
```python
def test_above_threshold_alert_triggered():
    """임계치 초과 시 알림 발송"""
    # Given: 중복 1건 (threshold=0)
    # When: 임계치 확인
    # Then: 알림 발송 플래그 True
```

### 3.2 알림 메시지 포맷 테스트

#### Test Case 3.2.1: 중복 데이터 알림 메시지
```python
def test_duplicate_alert_message_format():
    """중복 데이터 알림 메시지 포맷"""
    # Given: 중복 2건
    # When: 메시지 생성
    # Then: 명확한 경고 메시지, 상세 정보 포함
```

#### Test Case 3.2.2: 누락 데이터 알림 메시지
```python
def test_missing_data_alert_message_format():
    """누락 데이터 알림 메시지 포맷"""
    # Given: 누락 3건
    # When: 메시지 생성
    # Then: 명확한 경고 메시지, 누락 경기 목록
```

### 3.3 알림 발송 테스트 (Mocking)

#### Test Case 3.3.1: 이메일 알림 (Mock)
```python
def test_send_email_alert(mock_email_service):
    """이메일 알림 발송 (Mock)"""
    # Given: 알림 메시지
    # When: 이메일 발송
    # Then: email_service.send() 호출 확인
```

#### Test Case 3.3.2: Slack 알림 (Mock)
```python
def test_send_slack_alert(mock_slack_service):
    """Slack 알림 발송 (Mock)"""
    # Given: 알림 메시지
    # When: Slack 발송
    # Then: slack_service.post() 호출 확인
```

---

## 🧪 Phase 4: 통합 테스트

### 테스트 파일: `tests/test_validation_integration.py`

### 4.1 전체 검증 워크플로우 테스트

#### Test Case 4.1.1: 정상 시나리오 E2E
```python
def test_validation_workflow_success(db_repo):
    """정상 데이터 수집 후 검증 전체 플로우"""
    # Given: 정상적으로 수집된 데이터
    # When: 검증 파이프라인 실행
    # Then: 
    #   - 쿼리 실행 성공
    #   - 리포트 생성 (PASS)
    #   - 알림 미발송
    #   - 로그 기록
```

#### Test Case 4.1.2: 중복 데이터 발견 시나리오
```python
def test_validation_workflow_with_duplicates(db_repo, mock_alert):
    """중복 데이터 발견 시 전체 플로우"""
    # Given: 중복 match_id 포함 데이터
    # When: 검증 파이프라인 실행
    # Then:
    #   - 중복 탐지
    #   - 리포트 생성 (FAIL)
    #   - 알림 발송
    #   - 상세 로그 기록
```

#### Test Case 4.1.3: 누락 데이터 발견 시나리오
```python
def test_validation_workflow_with_missing_games(db_repo, mock_alert):
    """누락 경기 발견 시 전체 플로우"""
    # Given: 예상보다 적은 경기 데이터
    # When: 검증 파이프라인 실행
    # Then:
    #   - 누락 탐지
    #   - 리포트 생성 (FAIL)
    #   - 알림 발송
    #   - 누락 경기 목록 포함
```

### 4.2 Daily Collection 통합 테스트

#### Test Case 4.2.1: 수집 후 자동 검증
```python
def test_daily_collection_with_validation(db_repo, mock_api):
    """일별 수집 완료 후 자동 검증 실행"""
    # Given: 일별 수집 스크립트 실행
    # When: 수집 완료
    # Then:
    #   - 검증 자동 실행
    #   - 리포트 생성
    #   - 결과 기록
```

---

## 🧪 Phase 5: 성능 및 엣지 케이스 테스트

### 5.1 성능 테스트

#### Test Case 5.1.1: 대량 데이터 검증
```python
def test_validation_performance_large_dataset(db_repo):
    """1000+ 경기 데이터 검증 성능"""
    # Given: 1000개의 경기 데이터
    # When: 검증 실행
    # Then: 10초 이내 완료
```

### 5.2 엣지 케이스

#### Test Case 5.2.1: 데이터가 없는 경우
```python
def test_validation_with_no_data(db_repo):
    """수집된 데이터가 없을 때"""
    # Given: 빈 데이터베이스
    # When: 검증 실행
    # Then: 적절한 에러 메시지 또는 경고
```

#### Test Case 5.2.2: 부분적으로 완료된 경기
```python
def test_validation_with_incomplete_games(db_repo):
    """진행 중인 경기 처리"""
    # Given: is_completed=False인 경기
    # When: 검증 실행
    # Then: 진행 중 경기 제외하고 검증
```

---

## 📁 테스트 파일 구조

```
tests/
├── validation/
│   ├── test_validation_queries.py      # Phase 1: 쿼리 테스트
│   ├── test_report_generator.py        # Phase 2: 리포트 테스트
│   └── test_alert_manager.py           # Phase 3: 알림 테스트
├── test_validation_integration.py      # Phase 4: 통합 테스트
└── conftest.py                         # Fixtures 추가
```

---

## 🔧 테스트 Fixtures 계획

### conftest.py에 추가할 Fixtures

```python
@pytest.fixture
def sample_game_data():
    """테스트용 경기 데이터"""
    
@pytest.fixture
def db_with_duplicates(db_repo):
    """중복 데이터가 포함된 DB"""
    
@pytest.fixture
def db_with_missing_games(db_repo):
    """누락된 경기가 있는 DB"""
    
@pytest.fixture
def mock_alert_service():
    """알림 서비스 Mock"""
    
@pytest.fixture
def validation_config():
    """검증 설정"""
```

---

## ✅ 테스트 커버리지 목표

- **Line Coverage**: 90% 이상
- **Branch Coverage**: 85% 이상
- **Critical Path**: 100% (중복 탐지, 누락 탐지, 알림 발송)

---

## 🚀 테스트 실행 계획

### 1. 개발 중
```bash
# 특정 테스트만 실행
pytest tests/validation/test_validation_queries.py -v

# 통합 테스트 제외
pytest -m "not integration"
```

### 2. CI/CD
```bash
# 모든 테스트 실행
pytest tests/ -v --cov=src/validation --cov-report=html

# 커버리지 체크
pytest --cov=src/validation --cov-fail-under=90
```

---

## 📝 다음 단계

1. ✅ 테스트 계획 검토 및 승인
2. 🔨 테스트 fixtures 작성 (conftest.py)
3. 🔨 Phase 1 테스트 작성 (queries)
4. 🔨 Phase 2-3 테스트 작성 (report, alert)
5. 🔨 Phase 4 통합 테스트 작성
6. ✅ 구현과 함께 테스트 실행 및 검증


## 구체적인 계획과 가이드
1. docs/TEST_CASES_DETAILED.md (상세 구현)
2. docs/TEST_EXECUTION_GUIDE.md (실행 가이드)
3. docs/TEST_SUMMARY.md (전체 요약)

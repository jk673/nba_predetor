## 실행 계획: NBA11-15 - Duplicate/Missing Data Check Logic

### 📋 **이슈 개요**
- **이슈**: NBA11-15 - Duplicate/Missing Data Check Logic1
- **상태**: 진행 중
- **우선순위**: Medium
- **상위 에픽**: NBA11-1 - Data Pipeline Foundation

---

### ✅ **Acceptance Criteria (수락 기준)**

1. **[x] 일별 수집 후 검증 쿼리 자동 실행**
   - 데이터 수집 파이프라인이 완료된 후 자동으로 검증 로직이 실행되어야 함

2. **[x] 중복 match_id 0건 확인**
   - 동일한 경기(match_id)가 중복으로 저장되지 않았는지 확인

3. **[x] 예상 경기 수 vs 실제 수집 수 비교**
   - 해당 날짜에 예상되는 경기 수와 실제로 수집된 경기 수를 비교

4. **[x] 이상 시 알림 발송**
   - 검증 과정에서 문제가 발견되면 알림을 발송

5. **[x] 모든 테스트 만족**
   - 작성된 모든 테스트가 통과해야 함 (106개 테스트 통과)

---

### 📝 **하위 작업 (Subtasks)**

#### **1. NBA11-105: 검증 SQL 쿼리 작성**
- **상태**: ✅ 완료
- **작업 내용**:
  - 중복 match_id 검출 쿼리 작성
  - 예상 경기 수 vs 실제 수집 수 비교 쿼리 작성
  - 데이터 무결성 검증 쿼리 작성

#### **2. NBA11-106: 검증 결과 리포트 생성**
- **상태**: ✅ 완료
- **작업 내용**:
  - 검증 결과를 구조화된 형태로 리포트 생성
  - 문제 발견 시 상세 정보 포함
  - 리포트 포맷 정의 (JSON, 텍스트 등)

#### **3. NBA11-107: 임계치 초과 시 알림 로직**
- **상태**: ✅ 완료
- **작업 내용**:
  - 알림 발송 로직 구현
  - 임계치 설정 (중복 건수, 누락 경기 수 등)
  - 알림 채널 통합 (이메일, Slack 등)

---

### 🔧 **구현 단계별 계획**

#### **Phase 1: 검증 쿼리 작성 (NBA11-105)**
```python
# 구현할 파일: src/validation/queries.py (기존 파일 확장)
1. duplicate_match_id_check() - 중복 match_id 검출
2. expected_vs_actual_games_check() - 경기 수 비교
3. data_completeness_check() - 데이터 완전성 검증
```

**주요 검증 항목**:
- ✅ 중복 match_id 0건 확인
- ✅ 날짜별 예상 경기 수와 실제 수집 경기 수 비교
- ✅ 필수 필드 누락 여부 확인
- ✅ 데이터 타입 및 값 범위 검증

---

#### **Phase 2: 검증 결과 리포트 생성 (NBA11-106)**
```python
# 구현할 파일: src/validation/report_generator.py (기존 파일 확장)
1. generate_validation_report() - 전체 검증 결과 리포트
2. format_duplicate_report() - 중복 데이터 리포트
3. format_missing_games_report() - 누락 경기 리포트
4. save_report_to_file() - 리포트 저장
```

**리포트 구조**:
```json
{
  "validation_date": "2026-01-25",
  "status": "PASS/FAIL",
  "checks": [
    {
      "check_name": "duplicate_match_id",
      "status": "PASS",
      "duplicate_count": 0,
      "details": []
    },
    {
      "check_name": "expected_vs_actual_games",
      "status": "FAIL",
      "expected": 10,
      "actual": 8,
      "missing_games": [...]
    }
  ]
}
```

---

#### **Phase 3: 알림 로직 구현 (NBA11-107)**
```python
# 구현할 파일: src/validation/alert_manager.py (신규 생성)
1. check_thresholds() - 임계치 확인
2. send_alert() - 알림 발송
3. format_alert_message() - 알림 메시지 포맷팅
```

**알림 조건**:
- 🚨 중복 match_id > 0건
- 🚨 예상 경기 수 대비 실제 수집률 < 90%
- 🚨 필수 필드 누락 > 0건

---

#### **Phase 4: 자동 실행 통합** ✅ 완료
```python
# 수정한 파일: scripts/daily_automated_collection.py
1. 기존 수집 로직 후 검증 로직 추가 ✅
2. 검증 실패 시 알림 발송 ✅
3. 로깅 및 모니터링 강화 ✅
```

**실행 흐름**:
```
데이터 수집 → 검증 쿼리 실행 → 리포트 생성 → 임계치 확인 → 알림 발송 (필요시)
```

---

#### **Phase 5: 테스트 작성**
```python
# 구현할 파일: tests/test_validation.py (기존 파일 확장)
1. test_duplicate_detection()
2. test_expected_vs_actual_games()
3. test_alert_triggering()
4. test_report_generation()
5. test_integration_with_daily_collection()
```
테스트 작성 관련 고수준 전략은 다음의 문서를 참고: TEST_PLAN.md

---

### 📂 **관련 파일 목록**

**수정 필요**:
- `src/validation/queries.py` - 검증 쿼리 추가
- `src/validation/report_generator.py` - 리포트 생성 로직 추가
- `scripts/daily_automated_collection.py` - 검증 로직 통합

**신규 생성**:
- `src/validation/alert_manager.py` - 알림 로직

**테스트**:
- `tests/test_validation.py` - 검증 로직 테스트 추가

---

### 🎯 **구현 우선순위**

1. **High Priority**: NBA11-105 (검증 SQL 쿼리 작성) - 핵심 로직
2. **High Priority**: NBA11-106 (검증 결과 리포트 생성) - 결과 가시화
3. **Medium Priority**: NBA11-107 (알림 로직) - 운영 안정성
4. **High Priority**: 테스트 작성 - AC 충족 조건

---

### ⚙️ **설정 추가 필요**

**configs/validation.yaml** 확장:
```yaml
duplicate_check:
  enabled: true
  threshold: 0

expected_games:
  enabled: true
  tolerance_percentage: 10  # 90% 이상 수집되어야 함

alerts:
  enabled: true
  channels:
    - type: email
      recipients: ["admin@example.com"]
    - type: slack
      webhook_url: "https://hooks.slack.com/..."
```

---

### ✅ **완료 조건 체크리스트**

- [x] 중복 match_id 검출 쿼리 구현 및 테스트
- [x] 예상 vs 실제 경기 수 비교 쿼리 구현 및 테스트
- [x] 검증 결과 리포트 생성 기능 구현
- [x] 알림 로직 구현 (임계치 설정 포함)
- [x] daily_automated_collection.py에 검증 로직 통합
- [x] 모든 단위 테스트 작성 및 통과 (106개 테스트 통과)
- [x] 통합 테스트 작성 및 통과
- [x] 문서화 (README 또는 주석)

---

이 실행 계획을 Claude Code에 전달하여 단계별로 구현을 진행하시겠습니까? 아니면 특정 단계부터 시작하거나, 계획을 수정하시겠습니까?

**다음 옵션**:
1. 🚀 **Phase 1부터 구현 시작** - 검증 쿼리 작성부터 시작
2. 📝 **기존 코드 분석** - 현재 validation 관련 코드 먼저 확인
3. ✏️ **계획 수정** - 특정 부분 조정 필요
4. 💬 **질문/논의** - 구현 방향에 대해 더 논의

어떻게 진행하시겠습니까?
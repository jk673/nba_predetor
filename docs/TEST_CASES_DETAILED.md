# 상세 테스트 케이스 구현 가이드

## Phase 1: 검증 쿼리 테스트 상세 구현

### 파일: `tests/validation/test_validation_queries.py`

이 섹션은 `src/validation/queries.py`의 검증 쿼리 함수들을 테스트합니다.

---

## 1.1 중복 match_id 검출 테스트

### Test 1.1.1: `test_no_duplicate_match_ids`

**목적**: 중복이 없는 정상 케이스에서 빈 결과 반환 확인

```python
def test_no_duplicate_match_ids(db_repo):
    """중복이 없을 때 빈 결과 반환"""
    # Arrange: 고유한 match_id를 가진 경기 3개 생성
    home_team = db_repo.upsert_team({
        "team_id": "lal",
        "name": "Lakers",
        "abbreviation": "LAL"
    })
    away_team = db_repo.upsert_team({
        "team_id": "gsw",
        "name": "Warriors",
        "abbreviation": "GSW"
    })
    
    for i in range(3):
        db_repo.upsert_game({
            "game_id": 1000 + i,
            "match_id": f"match_{i}",  # 고유한 match_id
            "home_team_id": home_team.id,
            "away_team_id": away_team.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    # Act: 중복 검사 실행
    from src.validation.queries import check_duplicate_match_ids
    duplicates = check_duplicate_match_ids(db_repo, date="2024-01-15")
    
    # Assert: 중복 0건
    assert len(duplicates) == 0
    assert duplicates == []
```

**검증 포인트**:
- 결과가 빈 리스트인가?
- DB 쿼리가 정확히 실행되었는가?

---

### Test 1.1.2: `test_detect_duplicate_match_ids`

**목적**: 중복 match_id를 정확히 탐지

```python
def test_detect_duplicate_match_ids(db_repo):
    """중복 match_id 정확히 탐지"""
    # Arrange: 동일한 match_id를 가진 경기 2건
    home_team = db_repo.upsert_team({
        "team_id": "lal",
        "name": "Lakers",
        "abbreviation": "LAL"
    })
    away_team = db_repo.upsert_team({
        "team_id": "gsw",
        "name": "Warriors",
        "abbreviation": "GSW"
    })
    
    # 첫 번째 경기
    db_repo.upsert_game({
        "game_id": 1001,
        "match_id": "duplicate_match",  # 중복될 match_id
        "home_team_id": home_team.id,
        "away_team_id": away_team.id,
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "is_completed": True
    })
    
    # 두 번째 경기 (동일한 match_id)
    db_repo.upsert_game({
        "game_id": 1002,
        "match_id": "duplicate_match",  # 중복
        "home_team_id": home_team.id,
        "away_team_id": away_team.id,
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "is_completed": True
    })
    
    # Act: 중복 검사 실행
    from src.validation.queries import check_duplicate_match_ids
    duplicates = check_duplicate_match_ids(db_repo, date="2024-01-15")
    
    # Assert: 중복 1건 반환
    assert len(duplicates) == 1
    assert duplicates[0]["match_id"] == "duplicate_match"
    assert duplicates[0]["count"] == 2
    assert "game_ids" in duplicates[0]
    assert len(duplicates[0]["game_ids"]) == 2
```

**검증 포인트**:
- 중복 건수가 정확한가?
- match_id가 올바르게 반환되는가?
- 중복된 game_id 목록이 포함되는가?

---

### Test 1.1.3: `test_multiple_duplicate_match_ids`

**목적**: 여러 개의 중복 match_id를 모두 탐지

```python
def test_multiple_duplicate_match_ids(db_repo):
    """여러 개의 중복 match_id 모두 탐지"""
    # Arrange: 3개의 서로 다른 match_id가 각각 2번씩 중복
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    # 중복 세트 1
    for i in [1, 2]:
        db_repo.upsert_game({
            "game_id": 1000 + i,
            "match_id": "dup_1",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    # 중복 세트 2
    for i in [3, 4]:
        db_repo.upsert_game({
            "game_id": 1000 + i,
            "match_id": "dup_2",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    # 중복 세트 3
    for i in [5, 6]:
        db_repo.upsert_game({
            "game_id": 1000 + i,
            "match_id": "dup_3",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    # Act
    from src.validation.queries import check_duplicate_match_ids
    duplicates = check_duplicate_match_ids(db_repo, date="2024-01-15")
    
    # Assert: 중복 3건 모두 탐지
    assert len(duplicates) == 3
    match_ids = [d["match_id"] for d in duplicates]
    assert "dup_1" in match_ids
    assert "dup_2" in match_ids
    assert "dup_3" in match_ids
    
    # 각 중복은 정확히 2건씩
    for dup in duplicates:
        assert dup["count"] == 2
```

**검증 포인트**:
- 모든 중복이 빠짐없이 탐지되는가?
- 각 중복의 건수가 정확한가?

---

## 1.2 예상 vs 실제 경기 수 비교 테스트

### Test 1.2.1: `test_all_games_collected`

**목적**: 모든 경기가 수집된 경우 100% 일치 확인

```python
def test_all_games_collected(db_repo):
    """예상 경기 수와 실제 수집 수가 일치"""
    # Arrange: 10경기 생성 (예상 10경기)
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    target_date = datetime(2024, 1, 15)
    for i in range(10):
        db_repo.upsert_game({
            "game_id": 2000 + i,
            "match_id": f"match_{i}",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": target_date,
            "season": 2024,
            "is_completed": True
        })
    
    # Act: 예상 10경기와 비교
    from src.validation.queries import compare_expected_vs_actual_games
    result = compare_expected_vs_actual_games(
        db_repo, 
        date="2024-01-15",
        expected_count=10
    )
    
    # Assert: 100% 일치
    assert result["expected"] == 10
    assert result["actual"] == 10
    assert result["match_rate"] == 100.0
    assert result["missing_count"] == 0
    assert result["status"] == "PASS"
```

**검증 포인트**:
- 일치율이 정확히 100%인가?
- 누락 건수가 0인가?
- 상태가 "PASS"인가?

---

### Test 1.2.2: `test_missing_games_detected`

**목적**: 누락된 경기를 정확히 탐지

```python
def test_missing_games_detected(db_repo):
    """누락된 경기 탐지"""
    # Arrange: 10경기 예상, 7경기만 수집
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    target_date = datetime(2024, 1, 15)
    # 7경기만 생성
    for i in range(7):
        db_repo.upsert_game({
            "game_id": 2000 + i,
            "match_id": f"match_{i}",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": target_date,
            "season": 2024,
            "is_completed": True
        })
    
    # Act: 예상 10경기와 비교
    from src.validation.queries import compare_expected_vs_actual_games
    result = compare_expected_vs_actual_games(
        db_repo,
        date="2024-01-15",
        expected_count=10
    )
    
    # Assert: 70% 일치, 3건 누락
    assert result["expected"] == 10
    assert result["actual"] == 7
    assert result["match_rate"] == 70.0
    assert result["missing_count"] == 3
    assert result["status"] == "FAIL"
```

**검증 포인트**:
- 일치율 계산이 정확한가? (7/10 = 70%)
- 누락 건수가 정확한가?
- 상태가 "FAIL"인가?

---

### Test 1.2.3: `test_extra_games_collected`

**목적**: 예상보다 많은 경기가 수집된 경우 탐지

```python
def test_extra_games_collected(db_repo):
    """예상보다 많은 경기 수집 시 탐지"""
    # Arrange: 10경기 예상, 12경기 수집
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    target_date = datetime(2024, 1, 15)
    # 12경기 생성
    for i in range(12):
        db_repo.upsert_game({
            "game_id": 2000 + i,
            "match_id": f"match_{i}",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": target_date,
            "season": 2024,
            "is_completed": True
        })
    
    # Act
    from src.validation.queries import compare_expected_vs_actual_games
    result = compare_expected_vs_actual_games(
        db_repo,
        date="2024-01-15",
        expected_count=10
    )
    
    # Assert: 120% 초과, 2건 초과
    assert result["expected"] == 10
    assert result["actual"] == 12
    assert result["match_rate"] == 120.0
    assert result["extra_count"] == 2
    assert result["status"] == "WARNING"  # 또는 "PASS" (정책에 따라)
```

**검증 포인트**:
- 초과 건수가 정확히 계산되는가?
- 적절한 상태 코드를 반환하는가?

---

## 1.3 데이터 완전성 검증 테스트

### Test 1.3.1: `test_missing_required_fields`

**목적**: 필수 필드가 NULL인 경우 탐지

```python
def test_missing_required_fields(db_repo):
    """필수 필드가 NULL인 경우 탐지"""
    # Arrange: 점수가 없는 경기 생성
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    # 정상 경기
    db_repo.upsert_game({
        "game_id": 3001,
        "match_id": "complete_game",
        "home_team_id": home.id,
        "away_team_id": away.id,
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "home_team_score": 110,
        "away_team_score": 105,
        "is_completed": True
    })
    
    # 점수 누락 경기
    db_repo.upsert_game({
        "game_id": 3002,
        "match_id": "incomplete_game",
        "home_team_id": home.id,
        "away_team_id": away.id,
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "home_team_score": None,  # 누락
        "away_team_score": None,  # 누락
        "is_completed": True
    })
    
    # Act
    from src.validation.queries import check_data_completeness
    issues = check_data_completeness(db_repo, date="2024-01-15")
    
    # Assert: 1건의 불완전한 데이터 탐지
    assert len(issues) == 1
    assert issues[0]["game_id"] == 3002
    assert "home_team_score" in issues[0]["missing_fields"]
    assert "away_team_score" in issues[0]["missing_fields"]
```

**검증 포인트**:
- NULL 필드를 정확히 탐지하는가?
- 누락된 필드 목록이 정확한가?

---

### Test 1.3.2: `test_invalid_data_types`

**목적**: 잘못된 데이터 타입/범위 탐지

```python
def test_invalid_data_types(db_repo):
    """잘못된 데이터 타입 탐지"""
    # Arrange: 음수 점수를 가진 경기
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    # 비정상 점수
    db_repo.upsert_game({
        "game_id": 3003,
        "match_id": "invalid_game",
        "home_team_id": home.id,
        "away_team_id": away.id,
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "home_team_score": -10,  # 음수
        "away_team_score": 105,
        "is_completed": True
    })
    
    # Act
    from src.validation.queries import check_data_validity
    issues = check_data_validity(db_repo, date="2024-01-15")
    
    # Assert: 이상 데이터 탐지
    assert len(issues) == 1
    assert issues[0]["game_id"] == 3003
    assert issues[0]["issue_type"] == "invalid_score"
    assert "home_team_score" in issues[0]["details"]
```

**검증 포인트**:
- 범위를 벗어난 값을 탐지하는가?
- 이상 유형이 명확히 분류되는가?

---

## 예상 쿼리 함수 시그니처

```python
# src/validation/queries.py

def check_duplicate_match_ids(db_repo, date: str) -> List[Dict]:
    """
    중복 match_id 검사
    
    Returns:
        [
            {
                "match_id": "duplicate_match",
                "count": 2,
                "game_ids": [1001, 1002]
            }
        ]
    """
    pass

def compare_expected_vs_actual_games(
    db_repo, 
    date: str, 
    expected_count: int
) -> Dict:
    """
    예상 vs 실제 경기 수 비교
    
    Returns:
        {
            "expected": 10,
            "actual": 7,
            "match_rate": 70.0,
            "missing_count": 3,
            "status": "FAIL"
        }
    """
    pass

def check_data_completeness(db_repo, date: str) -> List[Dict]:
    """
    필수 필드 완전성 검사
    
    Returns:
        [
            {
                "game_id": 3002,
                "match_id": "incomplete_game",
                "missing_fields": ["home_team_score", "away_team_score"]
            }
        ]
    """
    pass

def check_data_validity(db_repo, date: str) -> List[Dict]:
    """
    데이터 유효성 검사 (타입, 범위 등)
    
    Returns:
        [
            {
                "game_id": 3003,
                "issue_type": "invalid_score",
                "details": {"home_team_score": -10}
            }
        ]
    """
    pass
```

---

## Phase 2: 리포트 생성 테스트

### 파일: `tests/validation/test_report_generator.py`

이 섹션은 검증 결과를 구조화된 리포트로 생성하는 기능을 테스트합니다.

### Test 2.1: `test_generate_pass_report`

**목적**: 모든 검증이 통과한 경우 PASS 리포트 생성

```python
def test_generate_pass_report():
    """모든 검증 통과 시 PASS 리포트 생성"""
    # Arrange: 모든 검증 결과가 정상
    validation_results = {
        "duplicate_check": {
            "status": "PASS",
            "duplicates": []
        },
        "expected_vs_actual": {
            "status": "PASS",
            "expected": 10,
            "actual": 10,
            "match_rate": 100.0
        },
        "completeness_check": {
            "status": "PASS",
            "issues": []
        }
    }
    
    # Act: 리포트 생성
    from src.validation.report_generator import generate_validation_report
    report = generate_validation_report(
        validation_results,
        date="2024-01-15"
    )
    
    # Assert
    assert report["status"] == "PASS"
    assert report["validation_date"] == "2024-01-15"
    assert len(report["checks"]) == 3
    assert all(check["status"] == "PASS" for check in report["checks"])
```

**검증 포인트**:
- 전체 상태가 "PASS"인가?
- 모든 개별 검사가 "PASS"인가?
- 날짜가 정확히 기록되는가?

---

### Test 2.2: `test_generate_fail_report_with_duplicates`

**목적**: 중복이 발견된 경우 FAIL 리포트 생성

```python
def test_generate_fail_report_with_duplicates():
    """중복 발견 시 FAIL 리포트 생성"""
    # Arrange: 중복 1건 발견
    validation_results = {
        "duplicate_check": {
            "status": "FAIL",
            "duplicates": [
                {
                    "match_id": "dup_match",
                    "count": 2,
                    "game_ids": [1001, 1002]
                }
            ]
        },
        "expected_vs_actual": {
            "status": "PASS",
            "expected": 10,
            "actual": 10,
            "match_rate": 100.0
        },
        "completeness_check": {
            "status": "PASS",
            "issues": []
        }
    }
    
    # Act
    from src.validation.report_generator import generate_validation_report
    report = generate_validation_report(
        validation_results,
        date="2024-01-15"
    )
    
    # Assert
    assert report["status"] == "FAIL"
    assert report["validation_date"] == "2024-01-15"
    
    # 중복 검사 상세 확인
    dup_check = next(c for c in report["checks"] if c["check_name"] == "duplicate_match_id")
    assert dup_check["status"] == "FAIL"
    assert dup_check["duplicate_count"] == 1
    assert len(dup_check["details"]) == 1
    assert dup_check["details"][0]["match_id"] == "dup_match"
```

**검증 포인트**:
- 전체 상태가 "FAIL"인가?
- 중복 상세 정보가 포함되는가?
- 다른 검사 결과도 유지되는가?

---

### Test 2.3: `test_generate_fail_report_with_missing_games`

**목적**: 누락 경기 발견 시 FAIL 리포트 생성

```python
def test_generate_fail_report_with_missing_games():
    """누락 경기 발견 시 FAIL 리포트 생성"""
    # Arrange: 3경기 누락
    validation_results = {
        "duplicate_check": {
            "status": "PASS",
            "duplicates": []
        },
        "expected_vs_actual": {
            "status": "FAIL",
            "expected": 10,
            "actual": 7,
            "match_rate": 70.0,
            "missing_count": 3
        },
        "completeness_check": {
            "status": "PASS",
            "issues": []
        }
    }
    
    # Act
    from src.validation.report_generator import generate_validation_report
    report = generate_validation_report(
        validation_results,
        date="2024-01-15"
    )
    
    # Assert
    assert report["status"] == "FAIL"
    
    # 경기 수 비교 확인
    game_check = next(c for c in report["checks"] if c["check_name"] == "expected_vs_actual_games")
    assert game_check["status"] == "FAIL"
    assert game_check["expected"] == 10
    assert game_check["actual"] == 7
    assert game_check["missing_count"] == 3
```

**검증 포인트**:
- 누락 정보가 정확히 표시되는가?
- 일치율이 계산되어 있는가?

---

### Test 2.4: `test_report_json_format`

**목적**: 생성된 리포트가 유효한 JSON 형식인지 확인

```python
def test_report_json_format():
    """JSON 포맷 검증"""
    # Arrange
    validation_results = {
        "duplicate_check": {"status": "PASS", "duplicates": []},
        "expected_vs_actual": {"status": "PASS", "expected": 10, "actual": 10, "match_rate": 100.0},
        "completeness_check": {"status": "PASS", "issues": []}
    }
    
    # Act
    from src.validation.report_generator import generate_validation_report
    report = generate_validation_report(validation_results, date="2024-01-15")
    
    # JSON 변환 테스트
    import json
    json_str = json.dumps(report)
    parsed = json.loads(json_str)
    
    # Assert: 필수 필드 존재
    assert "validation_date" in parsed
    assert "status" in parsed
    assert "checks" in parsed
    assert isinstance(parsed["checks"], list)
```

**검증 포인트**:
- JSON 직렬화/역직렬화가 가능한가?
- 필수 필드가 모두 포함되는가?

---

### Test 2.5: `test_save_report_to_file`

**목적**: 리포트를 파일로 저장하는 기능 테스트

```python
def test_save_report_to_file(tmp_path):
    """리포트 파일 저장"""
    # Arrange
    report = {
        "validation_date": "2024-01-15",
        "status": "PASS",
        "checks": []
    }
    
    output_path = tmp_path / "validation_report_2024-01-15.json"
    
    # Act
    from src.validation.report_generator import save_report_to_file
    save_report_to_file(report, str(output_path))
    
    # Assert: 파일 생성 확인
    assert output_path.exists()
    
    # 내용 검증
    import json
    with open(output_path, 'r') as f:
        loaded = json.load(f)
    
    assert loaded["validation_date"] == "2024-01-15"
    assert loaded["status"] == "PASS"
```

**검증 포인트**:
- 파일이 생성되는가?
- 저장된 내용이 정확한가?
- 파일명 형식이 올바른가?

---

## Phase 3: 알림 로직 테스트

### 파일: `tests/validation/test_alert_manager.py`

이 섹션은 임계치 확인 및 알림 발송 로직을 테스트합니다.

### Test 3.1: `test_no_alert_when_below_threshold`

**목적**: 임계치 미만일 때 알림 미발송

```python
def test_no_alert_when_below_threshold():
    """임계치 미만 시 알림 미발송"""
    # Arrange: 중복 0건 (threshold=0)
    validation_report = {
        "status": "PASS",
        "checks": [
            {
                "check_name": "duplicate_match_id",
                "status": "PASS",
                "duplicate_count": 0
            }
        ]
    }
    
    config = {
        "duplicate_check": {"threshold": 0},
        "alerts": {"enabled": True}
    }
    
    # Act
    from src.validation.alert_manager import should_send_alert
    alert_needed = should_send_alert(validation_report, config)
    
    # Assert: 알림 불필요
    assert alert_needed is False
```

**검증 포인트**:
- 정상 상태에서 알림이 발송되지 않는가?
- 임계치 비교 로직이 정확한가?

---

### Test 3.2: `test_alert_when_duplicates_found`

**목적**: 중복 발견 시 알림 발송

```python
def test_alert_when_duplicates_found():
    """중복 발견 시 알림 발송"""
    # Arrange: 중복 2건 (threshold=0)
    validation_report = {
        "status": "FAIL",
        "checks": [
            {
                "check_name": "duplicate_match_id",
                "status": "FAIL",
                "duplicate_count": 2,
                "details": [
                    {"match_id": "dup1", "count": 2},
                    {"match_id": "dup2", "count": 2}
                ]
            }
        ]
    }
    
    config = {
        "duplicate_check": {"threshold": 0},
        "alerts": {"enabled": True}
    }
    
    # Act
    from src.validation.alert_manager import should_send_alert
    alert_needed = should_send_alert(validation_report, config)
    
    # Assert: 알림 필요
    assert alert_needed is True
```

**검증 포인트**:
- 임계치 초과 시 알림이 필요한가?
- 중복 건수가 정확히 계산되는가?

---

### Test 3.3: `test_alert_when_missing_games_exceed_tolerance`

**목적**: 누락 경기가 허용 범위를 초과할 때 알림 발송

```python
def test_alert_when_missing_games_exceed_tolerance():
    """누락 경기가 허용치 초과 시 알림"""
    # Arrange: 실제 수집률 70% (tolerance 90%)
    validation_report = {
        "status": "FAIL",
        "checks": [
            {
                "check_name": "expected_vs_actual_games",
                "status": "FAIL",
                "expected": 10,
                "actual": 7,
                "match_rate": 70.0,
                "missing_count": 3
            }
        ]
    }
    
    config = {
        "expected_games": {
            "tolerance_percentage": 90
        },
        "alerts": {"enabled": True}
    }
    
    # Act
    from src.validation.alert_manager import should_send_alert
    alert_needed = should_send_alert(validation_report, config)
    
    # Assert: 알림 필요
    assert alert_needed is True
```

**검증 포인트**:
- 허용치 계산이 정확한가? (90% 미만이면 알림)
- 임계치 설정이 올바르게 적용되는가?

---

### Test 3.4: `test_format_duplicate_alert_message`

**목적**: 중복 데이터 알림 메시지 포맷 검증

```python
def test_format_duplicate_alert_message():
    """중복 데이터 알림 메시지 포맷"""
    # Arrange
    validation_report = {
        "validation_date": "2024-01-15",
        "status": "FAIL",
        "checks": [
            {
                "check_name": "duplicate_match_id",
                "status": "FAIL",
                "duplicate_count": 2,
                "details": [
                    {"match_id": "dup1", "count": 2, "game_ids": [1001, 1002]},
                    {"match_id": "dup2", "count": 3, "game_ids": [2001, 2002, 2003]}
                ]
            }
        ]
    }
    
    # Act
    from src.validation.alert_manager import format_alert_message
    message = format_alert_message(validation_report)
    
    # Assert: 메시지 내용 확인
    assert "2024-01-15" in message
    assert "중복" in message or "duplicate" in message.lower()
    assert "dup1" in message
    assert "dup2" in message
    assert "2" in message  # 중복 건수
```

**검증 포인트**:
- 날짜가 포함되는가?
- 중복 상세 정보가 포함되는가?
- 메시지가 읽기 쉬운가?

---

### Test 3.5: `test_format_missing_games_alert_message`

**목적**: 누락 경기 알림 메시지 포맷 검증

```python
def test_format_missing_games_alert_message():
    """누락 경기 알림 메시지 포맷"""
    # Arrange
    validation_report = {
        "validation_date": "2024-01-15",
        "status": "FAIL",
        "checks": [
            {
                "check_name": "expected_vs_actual_games",
                "status": "FAIL",
                "expected": 10,
                "actual": 7,
                "match_rate": 70.0,
                "missing_count": 3
            }
        ]
    }
    
    # Act
    from src.validation.alert_manager import format_alert_message
    message = format_alert_message(validation_report)
    
    # Assert
    assert "2024-01-15" in message
    assert "10" in message  # 예상 수
    assert "7" in message   # 실제 수
    assert "70" in message or "70.0" in message  # 일치율
```

**검증 포인트**:
- 예상/실제 경기 수가 명시되는가?
- 일치율이 표시되는가?

---

### Test 3.6: `test_send_alert_with_mock` (Mock 사용)

**목적**: 실제 알림 서비스 호출을 Mock으로 검증

```python
from unittest.mock import Mock, patch

def test_send_alert_with_mock():
    """알림 발송 (Mock)"""
    # Arrange
    alert_message = "Test alert message"
    
    # Act
    from src.validation.alert_manager import send_alert
    
    with patch('src.validation.alert_manager.notification_service') as mock_service:
        send_alert(
            message=alert_message,
            channels=["email"],
            recipients=["admin@example.com"]
        )
        
        # Assert: notification_service.send() 호출 확인
        mock_service.send.assert_called_once()
        call_args = mock_service.send.call_args
        assert "admin@example.com" in str(call_args)
```

**검증 포인트**:
- 알림 서비스가 호출되는가?
- 올바른 파라미터가 전달되는가?

---

## Phase 4: 통합 테스트

### 파일: `tests/test_validation_integration.py`

전체 검증 워크플로우를 End-to-End로 테스트합니다.

### Test 4.1: `test_full_validation_workflow_success`

**목적**: 정상 데이터에 대한 전체 검증 플로우

```python
def test_full_validation_workflow_success(db_repo):
    """정상 데이터 수집 후 검증 전체 플로우"""
    # Arrange: 정상 데이터 준비
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    target_date = datetime(2024, 1, 15)
    for i in range(10):
        db_repo.upsert_game({
            "game_id": 5000 + i,
            "match_id": f"match_{i}",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": target_date,
            "season": 2024,
            "home_team_score": 100 + i,
            "away_team_score": 95 + i,
            "is_completed": True
        })
    
    # Act: 전체 검증 파이프라인 실행
    from src.validation.main_validator import run_validation_pipeline
    result = run_validation_pipeline(
        db_repo=db_repo,
        date="2024-01-15",
        expected_games=10
    )
    
    # Assert
    assert result["status"] == "PASS"
    assert result["report"]["status"] == "PASS"
    assert result["alert_sent"] is False
    
    # 모든 검사가 통과했는지 확인
    all_passed = all(
        check["status"] == "PASS" 
        for check in result["report"]["checks"]
    )
    assert all_passed is True
```

**검증 포인트**:
- 모든 검증 단계가 순차적으로 실행되는가?
- 정상 상태에서 알림이 발송되지 않는가?
- 리포트가 생성되는가?

---

### Test 4.2: `test_full_validation_workflow_with_duplicates`

**목적**: 중복 발견 시 전체 플로우

```python
from unittest.mock import patch

def test_full_validation_workflow_with_duplicates(db_repo):
    """중복 데이터 발견 시 전체 플로우"""
    # Arrange: 중복 데이터 준비
    home = db_repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
    away = db_repo.upsert_team({"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"})
    
    # 중복 match_id 생성
    for i in [1, 2]:
        db_repo.upsert_game({
            "game_id": 5000 + i,
            "match_id": "duplicate_match",  # 중복
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "home_team_score": 100,
            "away_team_score": 95,
            "is_completed": True
        })
    
    # Act: Mock 알림 서비스
    from src.validation.main_validator import run_validation_pipeline
    
    with patch('src.validation.alert_manager.send_alert') as mock_alert:
        result = run_validation_pipeline(
            db_repo=db_repo,
            date="2024-01-15",
            expected_games=2
        )
        
        # Assert
        assert result["status"] == "FAIL"
        assert result["report"]["status"] == "FAIL"
        assert result["alert_sent"] is True
        
        # 알림 발송 확인
        mock_alert.assert_called_once()
        
        # 중복 탐지 확인
        dup_check = next(
            c for c in result["report"]["checks"] 
            if c["check_name"] == "duplicate_match_id"
        )
        assert dup_check["status"] == "FAIL"
        assert dup_check["duplicate_count"] > 0
```

**검증 포인트**:
- 중복이 정확히 탐지되는가?
- 알림이 발송되는가?
- 리포트에 상세 정보가 포함되는가?

---

### Test 4.3: `test_validation_with_daily_collection`

**목적**: 일별 수집 후 자동 검증 통합 테스트

```python
def test_validation_with_daily_collection(db_repo, mock_statpal_api):
    """일별 수집 완료 후 자동 검증 실행"""
    # Arrange: Mock API 응답 설정
    mock_statpal_api.get_games_for_date.return_value = [
        {"game_id": 6001, "match_id": "m1", "home_team": "LAL", "away_team": "GSW"},
        {"game_id": 6002, "match_id": "m2", "home_team": "BOS", "away_team": "MIA"}
    ]
    
    # Act: 일별 수집 실행 (검증 포함)
    from scripts.daily_automated_collection import run_daily_collection_with_validation
    result = run_daily_collection_with_validation(
        db_repo=db_repo,
        date="2024-01-15"
    )
    
    # Assert
    assert result["collection"]["status"] == "SUCCESS"
    assert result["validation"]["status"] == "PASS"
    assert result["validation"]["report"] is not None
```

**검증 포인트**:
- 수집 후 검증이 자동 실행되는가?
- 수집과 검증 결과가 모두 기록되는가?

---

## Phase 5: Fixture 및 헬퍼 함수

### 파일: `tests/conftest.py`

공통으로 사용할 테스트 픽스처를 정의합니다.

```python
import pytest
from datetime import datetime
from src.db.repository import DatabaseRepository

@pytest.fixture
def db_repo():
    """In-memory 데이터베이스 Repository"""
    return DatabaseRepository(database_url="sqlite:///:memory:")

@pytest.fixture
def sample_teams(db_repo):
    """테스트용 팀 데이터"""
    teams = []
    team_data = [
        {"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"},
        {"team_id": "gsw", "name": "Warriors", "abbreviation": "GSW"},
        {"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"},
    ]
    for data in team_data:
        teams.append(db_repo.upsert_team(data))
    return teams

@pytest.fixture
def db_with_duplicates(db_repo, sample_teams):
    """중복 데이터가 포함된 DB"""
    home, away, _ = sample_teams
    
    # 중복 match_id
    for i in [1, 2]:
        db_repo.upsert_game({
            "game_id": 7000 + i,
            "match_id": "duplicate",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    return db_repo

@pytest.fixture
def db_with_missing_games(db_repo, sample_teams):
    """누락된 경기가 있는 DB (10경기 예상, 7경기만 존재)"""
    home, away, _ = sample_teams
    
    for i in range(7):
        db_repo.upsert_game({
            "game_id": 8000 + i,
            "match_id": f"match_{i}",
            "home_team_id": home.id,
            "away_team_id": away.id,
            "game_date": datetime(2024, 1, 15),
            "season": 2024,
            "is_completed": True
        })
    
    return db_repo

@pytest.fixture
def validation_config():
    """검증 설정"""
    return {
        "duplicate_check": {
            "enabled": True,
            "threshold": 0
        },
        "expected_games": {
            "enabled": True,
            "tolerance_percentage": 90
        },
        "alerts": {
            "enabled": True,
            "channels": ["email"]
        }
    }

@pytest.fixture
def mock_notification_service():
    """알림 서비스 Mock"""
    from unittest.mock import Mock
    mock = Mock()
    mock.send.return_value = True
    return mock
```

---

## 테스트 실행 순서

1. **Phase 1**: 검증 쿼리 테스트 (개별 함수 단위)
2. **Phase 2**: 리포트 생성 테스트 (리포트 포맷)
3. **Phase 3**: 알림 로직 테스트 (임계치 및 알림)
4. **Phase 4**: 통합 테스트 (전체 워크플로우)
5. **Phase 5**: 일별 수집과의 통합 테스트

## 커버리지 목표

- **queries.py**: 95% 이상
- **report_generator.py**: 90% 이상
- **alert_manager.py**: 90% 이상
- **main_validator.py**: 95% 이상


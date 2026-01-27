# PRD: Data Pipeline Foundation 종합 테스트

**문서 버전**: 1.0  
**작성일**: 2026-01-26  
**Epic**: NBA11-1 (Data Pipeline Foundation)  
**관련 이슈**: NBA11-230 ~ NBA11-234

---

## 1. 개요

### 1.1 목적

NBA Win Predictor 프로젝트의 데이터 파이프라인이 프로덕션 환경에서 안정적으로 동작하는지 검증하기 위한 종합 테스트 계획서입니다. 2024-25 시즌 데이터 수집의 완전성, 자동화 파이프라인의 안정성, 데이터 무결성을 체계적으로 검증합니다.

### 1.2 범위

| 테스트 영역 | Jira 이슈 | 하위 작업 수 |
|------------|-----------|-------------|
| 데이터 수집 완전성 | NBA11-230 | 3 |
| 자동화 파이프라인 | NBA11-231 | 2 |
| 중복 데이터 처리 | NBA11-232 | 2 |
| 누락 데이터 탐지 | NBA11-233 | 2 |
| 데이터 품질 | NBA11-234 | 2 |

**총 테스트 케이스**: 55개 (5개 영역 × 11개 하위 작업)

### 1.3 테스트 환경

- **OS**: Windows + WSL2 (Ubuntu 24.04)
- **Python**: 3.12.3
- **Database**: SQLite (`/home/chun/work/nba_predetor/nba_predictor.db`)
- **API**: nba_api (official NBA stats API wrapper)
- **CI/CD**: GitHub Actions

---

## 2. 테스트 영역별 상세 명세

### 2.1 영역 A: 데이터 수집 완전성 테스트 (NBA11-230)

**목표**: 2024-25 시즌의 모든 NBA 데이터가 완전하게 수집되었는지 검증

#### 2.1.1 Team Standing/Performance 검증 (NBA11-235)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| A-1-1 | 팀 수 확인 | 30개 팀 존재 | `SELECT COUNT(DISTINCT team_id) FROM standings` = 30 |
| A-1-2 | 필수 컬럼 존재 | wins, losses, home_record, away_record, conference, division, last_10, streak | 각 컬럼에 NULL이 아닌 값 존재 확인 |
| A-1-3 | 승률 계산 검증 | wins/(wins+losses) = win_pct | 랜덤 5개 팀 수동 검증 |
| A-1-4 | 컨퍼런스 분류 | East 15팀, West 15팀 | `GROUP BY conference` 결과 확인 |
| A-1-5 | 데이터 신선도 | updated_at이 24시간 이내 | `MAX(updated_at) > NOW() - INTERVAL 24 HOUR` |

**실행 명령**:
```bash
pytest tests/test_standings_completeness.py -v
python -m scripts.validate_standings
```

#### 2.1.2 Team Injury List 검증 (NBA11-236)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| A-2-1 | 팀 커버리지 | 30개 팀 모두 조회 시도 기록 존재 | 수집 로그에서 30개 팀 호출 확인 |
| A-2-2 | 상태값 분류 | Sidelined, GTD, Out 등 정규화 | `SELECT DISTINCT status FROM injuries` 결과 확인 |
| A-2-3 | 선수-팀 연결 | 모든 injury 레코드가 유효한 player_id 참조 | FK 제약조건 위반 0건 |
| A-2-4 | 부상 설명 | description 필드에 부상 내용 존재 | NULL description 비율 < 5% |
| A-2-5 | 날짜 유효성 | reported_date가 합리적 범위 | 미래 날짜 0건, 1년 이상 과거 0건 |

**실행 명령**:
```bash
pytest tests/test_injuries_completeness.py -v
```

#### 2.1.3 Player Stats 검증 (NBA11-237)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| A-3-1 | 선수 수 | 400명 이상 (30팀 × ~15명) | `SELECT COUNT(DISTINCT player_id) FROM player_stats` ≥ 400 |
| A-3-2 | 팀별 분포 | 각 팀당 최소 10명 | `GROUP BY team_id HAVING COUNT(*) < 10` = 0건 |
| A-3-3 | 핵심 스탯 존재 | PPG, RPG, APG, MPG, FG%, 3P% | 각 컬럼 NULL 비율 < 1% |
| A-3-4 | 값 범위 검증 | PPG: 0-50, MPG: 0-48, FG%: 0-1.0 | 범위 벗어난 값 0건 |
| A-3-5 | 스타 선수 검증 | 알려진 스타 선수 데이터 정확성 | LeBron, Curry, Giannis 등 수동 검증 |

**실행 명령**:
```bash
pytest tests/test_player_stats_completeness.py -v
python -m scripts.verify_star_players
```

---

### 2.2 영역 B: 자동화 파이프라인 테스트 (NBA11-231)

**목표**: cron job이 매일 정상적으로 실행되는지 확인

#### 2.2.1 Daily Automated Collection Script 검증 (NBA11-238)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| B-1-1 | cron 등록 확인 | crontab에 스케줄 존재 | `crontab -l \| grep collect_daily` |
| B-1-2 | 최근 실행 기록 | 24시간 내 실행 로그 존재 | 로그 파일 타임스탬프 확인 |
| B-1-3 | 실행 성공률 | 최근 7일 중 6일 이상 성공 | 로그에서 SUCCESS 카운트 |
| B-1-4 | 실행 시간 | 3시간 이내 완료 | 로그의 시작-종료 시간 차이 |
| B-1-5 | Rate Limit 준수 | 429 에러 0건 | 로그에서 429 에러 검색 |

**실행 명령**:
```bash
# cron 상태 확인
crontab -l

# 최근 로그 확인
tail -100 logs/collect_daily.log

# 자동 검증
pytest tests/test_cron_execution.py -v
```

#### 2.2.2 수동 트리거 테스트 (NBA11-239)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| B-2-1 | 수동 실행 | 에러 없이 완료 | `python scripts/collect_daily.py --dry-run` |
| B-2-2 | 단계별 실행 | 각 수집 단계 독립 실행 가능 | 개별 collector 테스트 |
| B-2-3 | 로그 출력 | 진행 상황 로그 정상 출력 | 로그 레벨별 출력 확인 |
| B-2-4 | 에러 핸들링 | API 실패 시 재시도 동작 | 네트워크 차단 후 테스트 |
| B-2-5 | 부분 실패 복구 | 중간 실패 후 재실행 시 이어서 진행 | 의도적 중단 후 재실행 |

**실행 명령**:
```bash
# Dry-run (실제 저장 없이 테스트)
python scripts/collect_daily.py --dry-run

# 특정 collector만 테스트
python -m src.collectors.standings --test-mode
python -m src.collectors.injuries --test-mode
python -m src.collectors.player_stats --test-mode
```

---

### 2.3 영역 C: 중복 데이터 처리 테스트 (NBA11-232)

**목표**: 동일 데이터 재수집 시 중복이 발생하지 않는지 확인

#### 2.3.1 중복 방지 메커니즘 검증 (NBA11-240)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| C-1-1 | 경기 중복 | game_id 중복 0건 | `SELECT game_id, COUNT(*) FROM games GROUP BY game_id HAVING COUNT(*) > 1` |
| C-1-2 | 선수 중복 | player_id 중복 0건 | 동일 쿼리로 players 테이블 확인 |
| C-1-3 | Upsert 동작 | 동일 데이터 2회 실행 시 레코드 수 불변 | 실행 전후 COUNT 비교 |
| C-1-4 | 업데이트 추적 | 변경 시 updated_at 갱신 | 동일 데이터 재실행 후 updated_at 변경 확인 |
| C-1-5 | 부상 복귀 처리 | 복귀 선수 레코드 정책대로 처리 | 부상→복귀 시나리오 테스트 |

**실행 명령**:
```bash
# 중복 검사 쿼리 실행
python -m src.validation.duplicate_check

# 강제 재수집 테스트
python scripts/test_duplicate_handling.py
```

#### 2.3.2 Upsert 시나리오 테스트 (NBA11-241)

| 테스트 ID | 테스트 항목 | 예상 동작 | 검증 방법 |
|-----------|------------|----------|----------|
| C-2-1 | 신규 경기 추가 | INSERT 실행 | 새 game_id 추가 확인 |
| C-2-2 | 경기 결과 업데이트 | UPDATE 실행 (score 변경) | 기존 레코드 score 갱신 확인 |
| C-2-3 | 선수 트레이드 | team_id 업데이트 | 선수의 team_id 변경 확인 |
| C-2-4 | 스탯 갱신 | 최신 스탯으로 덮어쓰기 | PPG 등 수치 변경 확인 |
| C-2-5 | 부상 상태 변경 | GTD → Out 업데이트 | status 필드 변경 확인 |

---

### 2.4 영역 D: 누락 데이터 탐지 테스트 (NBA11-233)

**목표**: 누락된 데이터를 정확히 감지하고 알림을 발송

#### 2.4.1 Missing Data Check Logic 검증 (NBA11-243)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| D-1-1 | 경기 수 검증 | 예상 경기 수 vs 실제 수집 수 비교 | 날짜 범위별 경기 수 검증 쿼리 사용 |
| D-1-2 | 팀별 경기 수 | 각 팀 82경기 기준 체크 | 팀별 홈+원정 경기 합계 검증 |
| D-1-3 | 점수 누락 | 완료 경기의 score NULL 탐지 | `WHERE status='Finished' AND (home_score IS NULL OR away_score IS NULL)` |
| D-1-4 | 날짜 갭 탐지 | 연속 날짜 중 빈 날짜 감지 | 날짜 시퀀스 검증 |
| D-1-5 | 팀 데이터 누락 | 30팀 미만 시 알림 | 팀 수 체크 로직 |

**실행 명령**:
```bash
# 누락 데이터 검사 실행
python -m src.validation.missing_data_check

# 상세 리포트 생성
python -m src.validation.generate_report --output reports/missing_data.html
```

#### 2.4.2 알림 시스템 검증 (NBA11-244)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| D-2-1 | 알림 트리거 | 임계치 초과 시 알림 발생 | 의도적 임계치 초과 후 알림 확인 |
| D-2-2 | 알림 내용 | 문제 상세 정보 포함 | 알림 메시지 내용 검증 |
| D-2-3 | 알림 채널 | 설정된 채널로 전송 | Slack/Email 등 수신 확인 |
| D-2-4 | 중복 알림 방지 | 동일 이슈 반복 알림 X | 연속 실행 시 알림 1회만 |
| D-2-5 | 알림 이력 | 발송 기록 저장 | 알림 로그 테이블 확인 |

---

### 2.5 영역 E: 데이터 품질 테스트 (NBA11-234)

**목표**: 수집된 데이터의 정확성과 일관성 검증

#### 2.5.1 데이터 정확성 검증 (NBA11-245)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| E-1-1 | 경기 결과 정확성 | 공식 기록과 일치 | 랜덤 10경기 NBA.com과 대조 |
| E-1-2 | 순위 정확성 | ESPN/NBA.com 순위와 일치 | 컨퍼런스 순위 비교 |
| E-1-3 | 선수 스탯 정확성 | 공식 스탯과 일치 | 상위 10명 선수 스탯 대조 |
| E-1-4 | 부상자 명단 정확성 | 공식 injury report와 일치 | 최근 부상자 5명 대조 |
| E-1-5 | 팀 정보 정확성 | 팀명, 약어, 컨퍼런스 정확 | 30팀 전수 검사 |

#### 2.5.2 데이터 일관성 검증 (NBA11-246)

| 테스트 ID | 테스트 항목 | 통과 기준 | 테스트 방법 |
|-----------|------------|----------|------------|
| E-2-1 | FK 정합성 | 고아 레코드 0건 | `LEFT JOIN` 후 NULL 체크 |
| E-2-2 | 팀 ID 일관성 | games, standings, players 간 team_id 일치 | CROSS 검증 쿼리 |
| E-2-3 | 날짜 형식 일관성 | 모든 테이블 동일 timezone | UTC 기준 확인 |
| E-2-4 | 상태값 일관성 | ENUM 값 정규화 | 허용되지 않은 상태값 0건 |
| E-2-5 | 승패 합계 | standings의 wins+losses = 실제 경기 수 | 집계 검증 |

---

## 3. 테스트 실행 계획

### 3.1 테스트 우선순위

| 우선순위 | 영역 | 이유 |
|---------|------|------|
| **P0 (Critical)** | C: 중복 데이터 처리 | 데이터 무결성의 기본 |
| **P0 (Critical)** | E: 데이터 품질 | 예측 모델 정확도에 직접 영향 |
| **P1 (High)** | A: 데이터 수집 완전성 | 피처 생성의 기반 |
| **P1 (High)** | D: 누락 데이터 탐지 | 운영 안정성 |
| **P2 (Medium)** | B: 자동화 파이프라인 | 운영 효율성 |

### 3.2 테스트 실행 순서

```
Phase 1: 기초 검증 (Day 1)
├── E-2: 데이터 일관성 검증
├── C-1: 중복 방지 메커니즘 검증
└── A-1: Team Standing 검증

Phase 2: 데이터 품질 (Day 2)
├── E-1: 데이터 정확성 검증
├── A-2: Team Injury List 검증
└── A-3: Player Stats 검증

Phase 3: 자동화 & 탐지 (Day 3)
├── B-1: Daily Collection Script 검증
├── B-2: 수동 트리거 테스트
├── D-1: Missing Data Check Logic 검증
└── D-2: 알림 시스템 검증

Phase 4: 시나리오 테스트 (Day 4)
└── C-2: Upsert 시나리오 테스트
```

### 3.3 테스트 자동화 전략

```bash
# 전체 테스트 실행
pytest tests/integration/ -v --tb=short

# 영역별 실행
pytest tests/integration/test_data_completeness.py -v  # 영역 A
pytest tests/integration/test_automation.py -v         # 영역 B
pytest tests/integration/test_duplicate_handling.py -v # 영역 C
pytest tests/integration/test_missing_detection.py -v  # 영역 D
pytest tests/integration/test_data_quality.py -v       # 영역 E
```

---

## 4. 통과/실패 기준

### 4.1 전체 통과 기준

- **P0 테스트**: 100% 통과 필수
- **P1 테스트**: 95% 이상 통과
- **P2 테스트**: 90% 이상 통과
- **전체**: 95% 이상 통과

### 4.2 블로커 정의

다음 조건 중 하나라도 발생 시 테스트 실패로 간주:

1. game_id 또는 player_id 중복 발생
2. FK 정합성 위반
3. 30개 팀 미만 수집
4. 완료 경기의 점수 누락
5. 알림 시스템 완전 실패

---

## 5. 산출물

### 5.1 테스트 코드

| 파일 | 설명 |
|------|------|
| `tests/integration/test_data_completeness.py` | 영역 A 테스트 |
| `tests/integration/test_automation.py` | 영역 B 테스트 |
| `tests/integration/test_duplicate_handling.py` | 영역 C 테스트 |
| `tests/integration/test_missing_detection.py` | 영역 D 테스트 |
| `tests/integration/test_data_quality.py` | 영역 E 테스트 |

### 5.2 검증 스크립트

| 스크립트 | 용도 |
|---------|------|
| `scripts/validate_standings.py` | 순위 데이터 수동 검증 |
| `scripts/verify_star_players.py` | 스타 선수 스탯 대조 |
| `scripts/test_duplicate_handling.py` | 중복 처리 시나리오 테스트 |

### 5.3 리포트

| 리포트 | 경로 |
|--------|------|
| 테스트 결과 요약 | `reports/test_summary.html` |
| 누락 데이터 리포트 | `reports/missing_data.html` |
| 품질 검사 리포트 | `reports/quality_check.html` |

---

## 6. 참조

### 6.1 관련 Jira 이슈

| 이슈 키 | 제목 | 상태 |
|--------|------|------|
| [NBA11-230](https://jimmykimmy5.atlassian.net/browse/NBA11-230) | 데이터 수집 완전성 테스트 | 진행 중 |
| [NBA11-231](https://jimmykimmy5.atlassian.net/browse/NBA11-231) | 자동화 파이프라인 테스트 | 진행 중 |
| [NBA11-232](https://jimmykimmy5.atlassian.net/browse/NBA11-232) | 중복 데이터 처리 테스트 | 진행 중 |
| [NBA11-233](https://jimmykimmy5.atlassian.net/browse/NBA11-233) | 누락 데이터 탐지 테스트 | 진행 중 |
| [NBA11-234](https://jimmykimmy5.atlassian.net/browse/NBA11-234) | 데이터 품질 테스트 | 진행 중 |

### 6.2 하위 작업

| 상위 이슈 | 하위 작업 키 | 하위 작업 제목 |
|----------|------------|--------------|
| NBA11-230 | [NBA11-235](https://jimmykimmy5.atlassian.net/browse/NBA11-235) | Team Standing/Performance 검증 |
| NBA11-230 | [NBA11-236](https://jimmykimmy5.atlassian.net/browse/NBA11-236) | Team Injury List 검증 |
| NBA11-230 | [NBA11-237](https://jimmykimmy5.atlassian.net/browse/NBA11-237) | Player Stats 검증 |
| NBA11-231 | [NBA11-238](https://jimmykimmy5.atlassian.net/browse/NBA11-238) | Daily Automated Collection Script 검증 |
| NBA11-231 | [NBA11-239](https://jimmykimmy5.atlassian.net/browse/NBA11-239) | 수동 트리거 테스트 |
| NBA11-232 | [NBA11-240](https://jimmykimmy5.atlassian.net/browse/NBA11-240) | 중복 방지 메커니즘 검증 |
| NBA11-232 | [NBA11-241](https://jimmykimmy5.atlassian.net/browse/NBA11-241) | Upsert 시나리오 테스트 |
| NBA11-233 | [NBA11-243](https://jimmykimmy5.atlassian.net/browse/NBA11-243) | Missing Data Check Logic 검증 |
| NBA11-233 | [NBA11-244](https://jimmykimmy5.atlassian.net/browse/NBA11-244) | 알림 시스템 검증 |
| NBA11-234 | [NBA11-245](https://jimmykimmy5.atlassian.net/browse/NBA11-245) | 데이터 정확성 검증 |
| NBA11-234 | [NBA11-246](https://jimmykimmy5.atlassian.net/browse/NBA11-246) | 데이터 일관성 검증 |

### 6.3 기술 문서

- `CLAUDE.md` - 프로젝트 컨벤션 및 가이드라인
- `docs/ARCHITECTURE.md` - 시스템 아키텍처
- `configs/validation.yaml` - Validation 설정

---

## 7. 변경 이력

| 버전 | 날짜 | 변경 내용 | 작성자 |
|-----|------|----------|--------|
| 1.0 | 2026-01-26 | 초기 작성 | Claude |
# PLAN.md - 현재 실행 계획

> ⚠️ **Claude Code 필독**: 이 파일은 현재 진행 중인 작업의 컨텍스트입니다.  
> 새 세션 시작 시 반드시 이 파일과 관련 PRD를 먼저 읽으세요.

---

## 📍 현재 작업

**Jira Issue**: NBA11-16 - 팀 초기 Elo 세팅
**PRD**: `PRD.md`
**Status**: ✅ 완료
**Last Updated**: 2026-01-26

---

## 🎯 목표 요약

NBA 30개 팀의 시즌별 Elo 레이팅을 저장하고 관리하는 시스템 구축:
1. `team_elo` 테이블 생성 (SQLAlchemy + Alembic)
2. 시즌 초기화 로직 (기본 1500 또는 carry-over)
3. CLI 명령어 제공
4. 정책 문서화

---

## 📋 Subtask 체크리스트

### Phase 1: 데이터 레이어 ✅

- [x] **TASK-1**: TeamElo SQLAlchemy 모델 정의
  - File: `src/db/schema.py` - `TeamEloRecord` 클래스 추가
  - 컬럼: id, team_id(FK), season(Integer), elo_rating, updated_at, created_at
  - Unique constraint: (team_id, season)
  - Test: `tests/db/test_team_elo_model.py` ✅ (10 passed, 1 skipped)

- [x] **TASK-2**: Alembic 마이그레이션 생성
  - File: `alembic/versions/4b740f97ed1d_add_team_elo_table.py`
  - Verify: upgrade/downgrade 테스트 완료 ✅

### Phase 2: 핵심 로직 ✅

- [x] **TASK-3**: EloInitializer 클래스 구현
  - File: `src/elo/initializer.py` ✅
  - Methods: initialize_season, calculate_carryover, get_previous_season, upsert_team_elo
  - Test: `tests/elo/test_initializer.py` ✅ (17 passed)

- [x] **TASK-4**: carry-over 로직 상세 구현
  - Formula: `new_elo = prev_elo * 0.75 + 1500 * 0.25` ✅
  - Edge cases: 전 시즌 데이터 없음 → 1500 폴백 ✅
  - Test: 경계값 테스트 (1700→1650, 1500→1500, 1300→1350) ✅

### Phase 3: CLI & 통합 ✅

- [x] **TASK-5**: CLI 스크립트 작성
  - File: `scripts/init_elo.py` ✅
  - Options: `--season`, `--force-reset`, `--no-carryover`, `--dry-run`, `--json-output`, `--verbose`
  - Test: dry-run 동작 확인 완료 ✅

- [x] **TASK-6**: 기존 Elo 엔진과 통합
  - Files: `src/elo/engine.py`, `src/db/repository.py` ✅
  - `get_team_rating()`: team_elo 테이블 우선 조회 ✅
  - `update_ratings()`: team_elo + elo_ratings 모두 업데이트 ✅
  - `reset_season_ratings()`: EloInitializer 통합 ✅
  - Test: `tests/elo/test_engine_integration.py` ✅ (11 tests)

### Phase 4: 문서화 ✅

- [x] **TASK-7**: 시즌 리셋 정책 문서화
  - File: `docs/elo-reset-policy.md` ✅
  - 내용: carry-over 공식, DB 구조, CLI 사용법, 프로그래매틱 사용, 자동화(GitHub Actions)

---

## 🔧 기술 스펙

### TeamElo 모델

```python
class TeamElo(Base):
    __tablename__ = "team_elo"
    
    id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    season = Column(String(10), nullable=False)  # "2024-25"
    elo_rating = Column(Float, nullable=False, default=1500.0)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (
        UniqueConstraint('team_id', 'season', name='uq_team_season'),
    )
    
    team = relationship("TeamRecord", back_populates="elo_ratings")
```

### Carry-over 공식

```python
CARRYOVER_WEIGHT = 0.75
DEFAULT_ELO = 1500.0

new_elo = prev_elo * CARRYOVER_WEIGHT + DEFAULT_ELO * (1 - CARRYOVER_WEIGHT)
```

### 시즌 문자열 형식

```
"YYYY-YY" 형식 (예: "2024-25", "2023-24")
```

---

## 📁 영향받는 파일

### 생성 (NEW)
```
src/elo/initializer.py          # EloInitializer 클래스
scripts/init_elo.py             # CLI 스크립트
docs/elo-reset-policy.md        # 정책 문서
tests/db/test_team_elo_model.py # 모델 테스트
tests/elo/test_initializer.py   # 초기화 로직 테스트
alembic/versions/xxxx_*.py      # 마이그레이션 (자동 생성)
```

### 수정 (MODIFY)
```
src/db/models.py                # TeamElo 클래스 추가
src/elo/__init__.py             # export 추가 (있다면)
```

### 확인 필요 (CHECK)
```
src/elo/engine.py               # 기존 구현 확인, 통합 방법 결정
src/db/session.py               # 세션 관리 패턴 확인
tests/conftest.py               # 기존 fixture 패턴 확인
```

---

## ⚠️ 주의사항 (CLAUDE.md 기반)

### 테스트 필수
- **모든 코드 변경에 pytest 필수** (CLAUDE.md 규칙)
- AC 항목마다 최소 1개 테스트 케이스
- 테스트 파일명: `test_<module_name>.py`

### DB 컨벤션
- GameRecord의 hybrid_property 패턴 참고하되, TeamElo는 단순하게 유지
- FK는 `teams.id` (Integer) 사용, `teams.team_id` (String) 아님
- SQLite 테스트 호환성 유지

### 커밋 규칙
- 작은 단위로 테스트 가능한 커밋
- 리팩토링과 기능 변경 분리

---

## 🚀 다음 액션

현재 시작해야 할 작업:

```
1. src/elo/ 디렉토리 구조 확인
2. src/db/models.py에서 기존 모델 패턴 확인
3. teams 테이블에 30개 팀 데이터 존재 확인
4. TASK-1 시작: TeamElo 모델 정의
```

---

## 📝 진행 로그

| Date | Action | Result |
|------|--------|--------|
| 2025-01-26 | PRD 작성 | ✅ `PRD.md` |
| 2025-01-26 | PLAN.md 작성 | ✅ 현재 파일 |
| 2026-01-26 | TASK-1: TeamElo 모델 정의 | ✅ `src/db/schema.py` |
| 2026-01-26 | TASK-2: Alembic 마이그레이션 | ✅ `4b740f97ed1d_add_team_elo_table.py` |
| 2026-01-26 | TASK-3: EloInitializer 클래스 | ✅ `src/elo/initializer.py` |
| 2026-01-26 | TASK-4: carry-over 로직 | ✅ 테스트 완료 (17 passed) |
| 2026-01-26 | TASK-5: CLI 스크립트 | ✅ `scripts/init_elo.py` |
| 2026-01-26 | TASK-6: 엔진 통합 | ✅ `engine.py`, `repository.py` 수정 |
| 2026-01-26 | TASK-7: 정책 문서화 | ✅ `docs/elo-reset-policy.md` |

---

## 🔗 참조 링크

- **Jira Issue**: NBA11-16
- **Parent Epic**: NBA11-2 (Elo Baseline Engine)
- **PRD**: `PRD.md`
- **CLAUDE.md**: 프로젝트 컨벤션 및 규칙
- **Architecture**: `docs/ARCHITECTURE.md`

---

## 💬 Claude Code에게

새 세션을 시작했다면:

1. **이 파일을 읽었습니까?** → 현재 작업 컨텍스트 파악
2. **PRD를 읽었습니까?** → `PRD.md`
3. **CLAUDE.md를 읽었습니까?** → 프로젝트 규칙 및 컨벤션
4. **체크리스트에서 ⬜인 다음 TASK를 찾으세요**
5. **해당 TASK 구현 후 이 파일의 체크리스트를 ✅로 업데이트하세요**

```bash
# 작업 시작 전 항상 실행
cat PLAN.md
cat PRD.md
cat CLAUDE.md
```
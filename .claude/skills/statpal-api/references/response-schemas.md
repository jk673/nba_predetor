# StatPal NBA API 응답 스키마

## 공통 패턴

### 경기(Match) 객체

모든 경기 관련 엔드포인트에서 사용되는 기본 구조:

```python
match = {
    "id": str,           # 경기 고유 ID
    "stats_id": str,     # 통계 ID (일부 엔드포인트)
    "date": str,         # "DD.MM.YYYY" 형식
    "time": str,         # "HH:MM" 형식
    "status": str,       # "Not Started", "Finished", "Live" 등
    "venue": str,        # 경기장 (season-schedule만)
    "home": TeamScore,
    "away": TeamScore
}
```

### 팀 스코어(TeamScore) 객체

```python
team_score = {
    "id": str,           # 팀 고유 ID
    "name": str,         # 팀 이름
    "q1": str,           # 1쿼터 점수
    "q2": str,           # 2쿼터 점수
    "q3": str,           # 3쿼터 점수
    "q4": str,           # 4쿼터 점수
    "ot": str,           # 연장전 점수 (없으면 빈 문자열)
    "totalscore": str    # 총점
}
```

---

## 엔드포인트별 루트 키

| 엔드포인트 | 루트 키 | 경기 배열 경로 |
|-----------|--------|---------------|
| `/livescores` | `livescores` | `["livescores"]["tournament"]["match"]` |
| `/daily/{offset}` | `scores` | `["scores"]["tournament"]["match"]` |
| `/season-schedule` | `scores` | `["scores"]["tournament"]["match"]` |
| `/standings` | `standings` | `["standings"]["tournament"]["league"]` |
| `/rosters/{team}` | `team` | `["team"]["player"]` |
| `/team-stats/{team}` | `statistics` | `["statistics"]["category"]` |
| `/injuries/{team}` | `team` | `["team"]["report"]` |
| `/odds` | `odds` | `["odds"]["category"]["matches"]["match"]` |

---

## 파싱 헬퍼 함수

### 라이브 스코어 파싱

```python
def parse_livescores(data: dict) -> list[dict]:
    """라이브 스코어에서 경기 목록 추출"""
    matches = data.get("livescores", {}).get("tournament", {}).get("match", [])
    return [
        {
            "id": m["id"],
            "date": m["date"],
            "time": m["time"],
            "status": m["status"],
            "home_team": m["home"]["name"],
            "away_team": m["away"]["name"],
            "home_score": int(m["home"]["totalscore"] or 0),
            "away_score": int(m["away"]["totalscore"] or 0),
        }
        for m in matches
    ]
```

### 순위표 파싱

```python
def parse_standings(data: dict) -> list[dict]:
    """순위표에서 팀 목록 추출"""
    teams = []
    leagues = data.get("standings", {}).get("tournament", {}).get("league", [])
    for league in leagues:
        conference = league["name"]
        for division in league.get("division", []):
            division_name = division["name"]
            for team in division.get("team", []):
                teams.append({
                    "conference": conference,
                    "division": division_name,
                    "name": team["name"],
                    "position": int(team["position"]),
                    "won": int(team["won"]),
                    "lost": int(team["lost"]),
                    "percentage": float(team["percentage"]),
                    "streak": team["streak"],
                })
    return teams
```

### 부상 정보 파싱

```python
def parse_injuries(data: dict) -> list[dict]:
    """부상 리포트에서 선수 목록 추출"""
    reports = data.get("team", {}).get("report", [])
    return [
        {
            "player_id": r["player_id"],
            "player_name": r["player_name"],
            "status": r["status"],
            "description": r["description"],
            "date": r["date"],
            "is_out": r["status"] == "Sidelined",
        }
        for r in reports
    ]
```

### 팀 로스터 파싱

```python
def parse_roster(data: dict) -> list[dict]:
    """팀 로스터에서 선수 목록 추출"""
    team_data = data.get("team", {})
    players = team_data.get("player", [])
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "number": p.get("number", ""),
            "position": p.get("position", ""),
            "age": int(p["age"]) if p.get("age") else None,
            "height": p.get("heigth", ""),  # API 오타 주의
            "weight": p.get("weigth", ""),  # API 오타 주의
            "salary": p.get("salary", ""),
        }
        for p in players
    ]
```

---

## 주의사항

### 필드명 오타
API 응답에 일부 오타가 있음:
- `heigth` (올바른: height)
- `weigth` (올바른: weight)
- `average_points_agains` (올바른: average_points_against)

### 숫자 타입
모든 숫자 값이 **문자열**로 반환됨. 계산 시 명시적 변환 필요:
```python
score = int(match["home"]["totalscore"] or 0)
percentage = float(team["percentage"])
```

### 빈 값 처리
일부 필드가 빈 문자열(`""`)로 반환될 수 있음:
```python
ot_score = match["home"]["ot"]
if ot_score:
    total_with_ot = int(ot_score)
```

### 날짜 형식 변환
```python
from datetime import datetime

def parse_date(date_str: str) -> datetime:
    """DD.MM.YYYY 형식을 datetime으로 변환"""
    return datetime.strptime(date_str, "%d.%m.%Y")
```
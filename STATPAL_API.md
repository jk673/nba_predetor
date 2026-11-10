# StatPal NBA API 치트시트

> Claude 및 AI 어시스턴트용 빠른 참조 문서  
> 상세 문서: `1. NBA Winner Est/StatPal API/` 폴더 참조

---

## 🔐 인증

| 항목 | 값 |
| :--- | :--- |
| Parameter | `access_key` (query string) |
| Format | UUID4 (예: `b5b07a3f-b019-4a18-8969-6045169feda9`) |
| Base URL | `https://statpal.io/api/v1/nba/` |

```python
# 기본 호출 패턴
import os
import requests

def fetch_nba(endpoint: str, params: dict = None) -> dict:
    base = "https://statpal.io/api/v1/nba"
    params = params or {}
    params["access_key"] = os.getenv("STATPAL_API_KEY")
    resp = requests.get(f"{base}/{endpoint}", params=params)
    resp.raise_for_status()
    return resp.json()
```

---

## 📡 엔드포인트 요약

| 기능 | Endpoint | Method | 업데이트 주기 | Path Params |
| :--- | :--- | :--- | :--- | :--- |
| 라이브 스코어 | `/livescores` | GET | 15초 | - |
| 일별 경기 (최근/예정) | `/daily/{day_offset}` | GET | 12시간 | `d-7` ~ `d7` |
| 시즌 전체 스케줄 | `/season-schedule` | GET | 1시간 | - |
| 순위 | `/standings` | GET | 1시간 | - |
| 팀 로스터 | `/rosters/{team_abbr}` | GET | 1시간 | 팀 약어 |
| 팀 스탯 | `/team-stats/{team_abbr}` | GET | 1시간 | 팀 약어 |
| 부상/정지 | `/injuries/{team_abbr}` | GET | 1시간 | 팀 약어 |
| 프리게임 배당 | `/odds` | GET | 30분 | - |

---

## 🏀 팀 약어 (team_abbreviation)

```
atl  bos  cha  chi  cle  dal  den  det  gs   hou
ind  lac  lal  mem  mia  mil  min  nj   no   ny
okc  orl  phi  phx  por  sa   sac  tor  utah wsh
```

---

## 📋 엔드포인트 상세

### 1. 라이브 스코어
```
GET /livescores
```
- 실시간 경기 스코어 (쿼터별 점수 포함)
- 응답 키: `livescores.tournament.match[]`

### 2. 일별 경기
```
GET /daily/{day_offset}
```
- `day_offset`: `d-7`, `d-6`, ..., `d-1` (과거) / `d1`, `d2`, ..., `d7` (미래)
- 응답 키: `scores.tournament.match[]`

### 3. 시즌 스케줄
```
GET /season-schedule
```
- 전체 시즌 일정 및 결과
- 응답 키: `scores.tournament.match[]`
- 추가 필드: `venue`, `stats_id`

### 4. 순위
```
GET /standings
```
- 컨퍼런스/디비전별 순위
- 응답 키: `standings.tournament.league[].division[].team[]`
- 주요 필드: `won`, `lost`, `percentage`, `streak`, `last_10`, `home_record`, `road_record`

### 5. 팀 로스터
```
GET /rosters/{team_abbr}
```
- 선수 목록 (나이, 포지션, 연봉, 신체 정보)
- 응답 키: `team.player[]`

### 6. 팀 스탯
```
GET /team-stats/{team_abbr}
```
- 카테고리별 선수 스탯 (Game, Shooting 등)
- 응답 키: `statistics.category[].player[]`

### 7. 부상/정지
```
GET /injuries/{team_abbr}
```
- 부상 및 출전 상태 리포트
- 응답 키: `team.report[]`
- 상태: `Sidelined`, `Game Time Decision` 등

### 8. 프리게임 배당
```
GET /odds
```
- 북메이커별 배당률
- 응답 키: `odds.category.matches.match[].odds.type[].bookmaker[]`

---

## ⚠️ Rate Limits & 에러 처리

### Rate Limits
| 엔드포인트 유형 | 권장 호출 간격 |
| :--- | :--- |
| Live Scores | 15초 이상 |
| 기타 엔드포인트 | 시간당 ~10회 이내 |

### HTTP 상태 코드
| 코드 | 의미 | 대응 |
| :--- | :--- | :--- |
| 200 | 성공 (단, `invalid-request` 체크 필요) | 응답 파싱 |
| 400 | 잘못된 파라미터 | 요청 형식 확인 |
| 401 | 인증 실패 | API 키 확인 |
| 404 | 리소스 없음 | 엔드포인트/파라미터 확인 |
| 429 | Rate Limited | Exponential backoff 적용 |
| 500 | 서버 오류 | 재시도 또는 지원팀 문의 |

### 에러 처리 패턴
```python
import time

def fetch_with_retry(endpoint: str, max_retries: int = 3) -> dict:
    for attempt in range(max_retries):
        try:
            return fetch_nba(endpoint)
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 429:
                wait = 2 ** attempt  # exponential backoff
                time.sleep(wait)
            else:
                raise
    raise Exception(f"Failed after {max_retries} retries")
```

---

## 🔧 환경 변수

```bash
STATPAL_API_KEY=your-uuid4-access-key
```

---

## 📚 관련 노트

- [[0. Overview]] - API 개요 및 인증
- [[1. Converage]] - NBA 커버리지 범위
- [[2. Accessing the API]] - 첫 API 호출
- [[3. Environmental Setup]] - Python/Node.js/PHP 설정
- [[4. Making and Handling API Requests]] - 요청 및 저장
- [[5. Error Handling & Troubleshooting]] - 에러 처리

---

## 💡 사용 예시

### 1. 라이브 스코어 조회

```python
# 현재 진행 중인 모든 경기 스코어
live = fetch_nba("livescores")
matches = live.get("livescores", {}).get("tournament", {}).get("match", [])

for match in matches:
    home = match["home"]
    away = match["away"]
    status = match["status"]
    
    print(f"[{status}] {home['name']} {home['totalscore']} - {away['totalscore']} {away['name']}")
    
    # 쿼터별 점수 출력
    if status != "Not Started":
        print(f"  Q1: {home['q1']}-{away['q1']} | Q2: {home['q2']}-{away['q2']} | "
              f"Q3: {home['q3']}-{away['q3']} | Q4: {home['q4']}-{away['q4']}")
```

### 2. 특정 날짜 경기 결과 조회

```python
# 어제 경기 결과
yesterday = fetch_nba("daily/d-1")
matches = yesterday.get("scores", {}).get("tournament", {}).get("match", [])

for match in matches:
    home = match["home"]
    away = match["away"]
    
    # 승자 표시
    home_score = int(home["totalscore"]) if home["totalscore"] else 0
    away_score = int(away["totalscore"]) if away["totalscore"] else 0
    winner = "🏆" if home_score > away_score else ""
    loser = "🏆" if away_score > home_score else ""
    
    print(f"{match['date']} {match['time']} | "
          f"{winner}{home['name']} {home_score} - {away_score} {away['name']}{loser}")
```

### 3. 순위표 조회

```python
# 컨퍼런스별 순위 조회
standings = fetch_nba("standings")
leagues = standings.get("standings", {}).get("tournament", {}).get("league", [])

for conference in leagues:
    print(f"\n=== {conference['name']} ===")
    
    for division in conference.get("division", []):
        print(f"\n--- {division['name']} ---")
        print(f"{'Rank':<5} {'Team':<25} {'W-L':<10} {'PCT':<8} {'Streak':<8} {'Last 10'}")
        print("-" * 70)
        
        for team in division.get("team", []):
            record = f"{team['won']}-{team['lost']}"
            print(f"{team['position']:<5} {team['name']:<25} {record:<10} "
                  f"{team['percentage']:<8} {team['streak']:<8} {team['last_10']}")
```

### 4. 팀 부상자 현황 조회

```python
# 특정 팀 부상자 리스트 (예: 미네소타)
injuries = fetch_nba("injuries/min")
reports = injuries.get("team", {}).get("report", [])

team_name = injuries.get("team", {}).get("name", "Unknown")
print(f"\n🏥 {team_name} 부상자 현황\n")

# 상태별 분류
sidelined = [r for r in reports if r["status"] == "Sidelined"]
gtd = [r for r in reports if "Game Time Decision" in r.get("description", "")]

if sidelined:
    print("❌ 결장 (Sidelined):")
    for r in sidelined:
        print(f"  - {r['player_name']}: {r['description']}")

if gtd:
    print("\n⚠️ 출전 미정 (GTD):")
    for r in gtd:
        print(f"  - {r['player_name']}: {r['status']}")
```

### 5. 팀 로스터 및 연봉 정보

```python
# 팀 로스터 조회 (예: 보스턴)
roster = fetch_nba("rosters/bos")
players = roster.get("team", {}).get("player", [])
team_name = roster.get("team", {}).get("name", "Unknown")

print(f"\n🏀 {team_name} Roster\n")
print(f"{'#':<4} {'Name':<20} {'Pos':<5} {'Age':<5} {'Height':<8} {'Salary'}")
print("-" * 60)

for p in sorted(players, key=lambda x: int(x.get("number", 0)) if x.get("number", "").isdigit() else 99):
    print(f"{p.get('number', '-'):<4} {p['name']:<20} {p['position']:<5} "
          f"{p['age']:<5} {p['heigth']:<8} {p.get('salary', 'N/A')}")
```

### 6. 팀 스탯 분석

```python
# 팀 선수별 스탯 조회 (예: 시카고)
stats = fetch_nba("team-stats/chi")
categories = stats.get("statistics", {}).get("category", [])

# Game 카테고리에서 득점 상위 5명
game_stats = next((c for c in categories if c["name"] == "Game"), None)
if game_stats:
    players = game_stats.get("player", [])
    # PPG 기준 정렬
    top_scorers = sorted(players, 
                         key=lambda x: float(x.get("points_per_game", 0)), 
                         reverse=True)[:5]
    
    print("\n📊 Top 5 Scorers (PPG)\n")
    print(f"{'Name':<20} {'PPG':<8} {'APG':<8} {'RPG':<8} {'MPG'}")
    print("-" * 50)
    
    for p in top_scorers:
        print(f"{p['name']:<20} {p['points_per_game']:<8} "
              f"{p['assists_per_game']:<8} {p['rebounds_per_game']:<8} {p['minutes']}")
```

### 7. 프리게임 배당률 조회

```python
# 오늘 경기 배당률
odds_data = fetch_nba("odds")
matches = (odds_data.get("odds", {})
                    .get("category", {})
                    .get("matches", {})
                    .get("match", []))

print("\n💰 Pre-Game Odds\n")

for match in matches:
    home = match["home"]["name"]
    away = match["away"]["name"]
    print(f"\n{match['date']} {match['time']} | {home} vs {away}")
    
    # 배당률 추출
    odds_types = match.get("odds", {}).get("type", [])
    for odds_type in odds_types:
        if odds_type["value"] == "3Way Result":
            for bookmaker in odds_type.get("bookmaker", []):
                print(f"  [{bookmaker['name']}]")
                for odd in bookmaker.get("odd", []):
                    print(f"    {odd['name']}: {odd['value']}")
```

### 8. 경기 예측용 데이터 수집 (종합)

```python
def get_matchup_data(home_abbr: str, away_abbr: str) -> dict:
    """두 팀의 맞대결 분석용 데이터 수집"""
    
    # 순위 정보
    standings = fetch_nba("standings")
    
    # 양 팀 부상자
    home_injuries = fetch_nba(f"injuries/{home_abbr}")
    away_injuries = fetch_nba(f"injuries/{away_abbr}")
    
    # 양 팀 스탯
    home_stats = fetch_nba(f"team-stats/{home_abbr}")
    away_stats = fetch_nba(f"team-stats/{away_abbr}")
    
    # 양 팀 로스터
    home_roster = fetch_nba(f"rosters/{home_abbr}")
    away_roster = fetch_nba(f"rosters/{away_abbr}")
    
    # 배당률
    odds = fetch_nba("odds")
    
    return {
        "standings": standings,
        "home": {
            "abbr": home_abbr,
            "injuries": home_injuries,
            "stats": home_stats,
            "roster": home_roster
        },
        "away": {
            "abbr": away_abbr,
            "injuries": away_injuries,
            "stats": away_stats,
            "roster": away_roster
        },
        "odds": odds
    }

# 사용 예시: 미네소타 vs 보스턴 맞대결 데이터
matchup = get_matchup_data("min", "bos")

# 부상자 수 비교
home_out = len([r for r in matchup["home"]["injuries"].get("team", {}).get("report", []) 
                if r["status"] == "Sidelined"])
away_out = len([r for r in matchup["away"]["injuries"].get("team", {}).get("report", []) 
                if r["status"] == "Sidelined"])

print(f"부상자 현황: MIN {home_out}명 결장 / BOS {away_out}명 결장")
```

### 9. 시즌 데이터 백필 (일괄 수집)

```python
import time

def backfill_recent_games(days: int = 7) -> list:
    """최근 N일간 경기 결과 수집"""
    all_matches = []
    
    for i in range(1, days + 1):
        try:
            data = fetch_nba(f"daily/d-{i}")
            matches = data.get("scores", {}).get("tournament", {}).get("match", [])
            all_matches.extend(matches)
            print(f"d-{i}: {len(matches)} games fetched")
            time.sleep(0.5)  # Rate limit 준수
        except Exception as e:
            print(f"d-{i}: Error - {e}")
    
    return all_matches

# 최근 7일 경기 수집
recent_games = backfill_recent_games(7)
print(f"\n총 {len(recent_games)}경기 수집 완료")
```

### 10. 전체 팀 부상자 현황 대시보드

```python
import time

TEAM_ABBRS = [
    "atl", "bos", "cha", "chi", "cle", "dal", "den", "det", "gs", "hou",
    "ind", "lac", "lal", "mem", "mia", "mil", "min", "nj", "no", "ny",
    "okc", "orl", "phi", "phx", "por", "sa", "sac", "tor", "utah", "wsh"
]

def get_league_injury_report() -> dict:
    """전체 리그 부상자 현황"""
    report = {}
    
    for abbr in TEAM_ABBRS:
        try:
            data = fetch_nba(f"injuries/{abbr}")
            team_name = data.get("team", {}).get("name", abbr.upper())
            injuries = data.get("team", {}).get("report", [])
            
            sidelined = [r for r in injuries if r["status"] == "Sidelined"]
            report[team_name] = {
                "abbr": abbr,
                "total": len(injuries),
                "sidelined": len(sidelined),
                "players": [r["player_name"] for r in sidelined]
            }
            
            time.sleep(0.3)  # Rate limit
        except Exception as e:
            print(f"{abbr}: Error - {e}")
    
    return report

# 부상자 많은 팀 순으로 정렬
injury_report = get_league_injury_report()
sorted_teams = sorted(injury_report.items(), 
                      key=lambda x: x[1]["sidelined"], 
                      reverse=True)

print("\n🏥 League Injury Report (Sidelined)\n")
for team, data in sorted_teams[:10]:
    print(f"{team}: {data['sidelined']}명 결장")
    for player in data["players"][:3]:
        print(f"  - {player}")
```
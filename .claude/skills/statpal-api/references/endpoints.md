# StatPal NBA API 엔드포인트 상세

Base URL: `https://statpal.io/api/v1/nba`

---

## 1. 라이브 스코어

### GET /livescores

실시간 NBA 경기 스코어 (쿼터별 점수 포함)

**업데이트 주기**: 15초

```bash
curl "https://statpal.io/api/v1/nba/livescores?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "livescores": {
    "sport": "basketball",
    "tournament": {
      "country": "usa",
      "id": "2545",
      "league": "Usa: Nba",
      "match": [
        {
          "date": "12.12.2025",
          "id": "1012269",
          "stats_id": "322112",
          "status": "Finished",
          "time": "01:00",
          "timer": "",
          "home": {
            "id": "2692",
            "name": "Houston Rockets",
            "q1": "29", "q2": "22", "q3": "27", "q4": "37",
            "ot": "",
            "totalscore": "115"
          },
          "away": {
            "id": "2670",
            "name": "Los Angeles Clippers",
            "q1": "29", "q2": "25", "q3": "28", "q4": "31",
            "ot": "",
            "totalscore": "113"
          }
        }
      ]
    }
  }
}
```

---

## 2. 최근/예정 경기

### GET /daily/{day_offset_token}

상대적 날짜 기준 경기 조회

**업데이트 주기**: 12시간

**Path Parameter**:
- `day_offset_token`: `d-7` ~ `d7` (예: `d-1`=어제, `d1`=내일)

**허용 값**: `d-7, d-6, d-5, d-4, d-3, d-2, d-1, d1, d2, d3, d4, d5, d6, d7`

```bash
curl "https://statpal.io/api/v1/nba/daily/d-1?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "scores": {
    "sport": "basketball",
    "tournament": {
      "country": "usa",
      "id": "2545",
      "league": "Usa: Nba",
      "match": [
        {
          "date": "09.12.2025",
          "id": "987036",
          "status": "Finished",
          "time": "00:00",
          "home": {
            "id": "2718",
            "name": "Indiana Pacers",
            "q1": "35", "q2": "31", "q3": "26", "q4": "24",
            "ot": "",
            "totalscore": "116"
          },
          "away": {
            "id": "2724",
            "name": "Sacramento Kings",
            "q1": "23", "q2": "28", "q3": "37", "q4": "17",
            "ot": "",
            "totalscore": "105"
          }
        }
      ]
    }
  }
}
```

---

## 3. 시즌 전체 일정

### GET /season-schedule

전체 시즌 일정 및 결과

**업데이트 주기**: 1시간

```bash
curl "https://statpal.io/api/v1/nba/season-schedule?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "scores": {
    "sport": "basketball",
    "tournament": {
      "country": "usa",
      "id": "2545",
      "league": "NBA",
      "season": "2025/2026",
      "match": [
        {
          "date": "11.10.2025",
          "id": "988739",
          "stats_id": "311748",
          "status": "After Over Time",
          "time": "00:00",
          "venue": "Frost Bank Center",
          "home": { ... },
          "away": { ... }
        }
      ]
    }
  }
}
```

---

## 4. 순위표

### GET /standings

컨퍼런스/디비전별 순위

**업데이트 주기**: 1시간

```bash
curl "https://statpal.io/api/v1/nba/standings?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "standings": {
    "sport": "basketball",
    "tournament": {
      "country": "usa",
      "id": "2545",
      "name": "USA: NBA",
      "season": "2025/2026",
      "league": [
        {
          "name": "Eastern Conference",
          "division": [
            {
              "name": "Atlantic",
              "team": [
                {
                  "id": "2712",
                  "name": "New York Knicks",
                  "position": "1",
                  "won": "17",
                  "lost": "7",
                  "percentage": ".708",
                  "gb": "-",
                  "home_record": "13-1",
                  "road_record": "4-6",
                  "last_10": "8-2",
                  "streak": "W4",
                  "average_points_for": "120.5",
                  "average_points_agains": "111.9",
                  "difference": "+8.6"
                }
              ]
            }
          ]
        }
      ]
    }
  }
}
```

---

## 5. 팀 로스터

### GET /rosters/{team_abbreviation}

팀별 선수 명단

**업데이트 주기**: 1시간

**Path Parameter**:
- `team_abbreviation`: 팀 약어

**팀 약어 목록**:
```
mem  mia  tor  chi  utah cha  okc  ny
no   det  den  wsh  orl  gs   sac  hou
dal  por  phx  lal  nj   mil  lac  atl
bos  cle  sa   phi  min  ind
```

```bash
curl "https://statpal.io/api/v1/nba/rosters/chi?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "team": {
    "id": "2685",
    "name": "Chicago Bulls",
    "abbreviation": "CHI",
    "season": "2025/2026",
    "player": [
      {
        "id": "4712793",
        "name": "Matas Buzelis",
        "number": "14",
        "position": "F",
        "age": "21",
        "heigth": "6' 8\"",
        "weigth": "209 lbs",
        "college": "--",
        "salary": "$5,455,560"
      }
    ],
    "image": "base64_encoded_team_logo..."
  }
}
```

---

## 6. 팀 통계

### GET /team-stats/{team_abbreviation}

선수별 상세 통계 (Game, Shooting 카테고리)

**업데이트 주기**: 1시간

```bash
curl "https://statpal.io/api/v1/nba/team-stats/chi?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "statistics": {
    "id": "2685",
    "team": "Chicago Bulls",
    "category": [
      {
        "name": "Game",
        "player": [
          {
            "id": "4397150",
            "name": "Coby White",
            "rank": "1",
            "games_played": "7",
            "games_started": "5",
            "minutes": "29.3",
            "points_per_game": "22.1",
            "rebounds_per_game": "2.7",
            "assists_per_game": "5.4",
            "steals_per_game": "0.6",
            "blocks_per_game": "0.0",
            "turnovers_per_game": "3.0",
            "fouls_per_game": "2.1"
          }
        ]
      },
      {
        "name": "Shooting",
        "player": [
          {
            "id": "4397150",
            "name": "Coby White",
            "fg_pct": "0.431",
            "three_point_pct": "0.302",
            "free_throws_pct": "0.804",
            "fg_made_per_game": "6.7",
            "fg_attempts_per_game": "0.156",
            "three_point_made_per_game": "2.3",
            "three_point_attempts_per_game": "7.6"
          }
        ]
      }
    ]
  }
}
```

---

## 7. 부상/결장 정보

### GET /injuries/{team_abbreviation}

팀별 부상 및 결장 리포트

**업데이트 주기**: 1시간

```bash
curl "https://statpal.io/api/v1/nba/injuries/chi?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "team": {
    "id": "2685",
    "name": "Chicago Bulls",
    "report": [
      {
        "player_id": "4397002",
        "player_name": "Ayo Dosunmu",
        "status": "Sidelined",
        "description": "Thumb - Expected to be out until at least Dec 14",
        "date": "11.12.2025"
      },
      {
        "player_id": "4395651",
        "player_name": "Coby White",
        "status": "Calf",
        "description": "Game Time Decision",
        "date": "11.12.2025"
      }
    ]
  }
}
```

**status 값**:
- `Sidelined`: 결장 확정
- 부위명 (예: `Calf`, `Ankle`): Game Time Decision

---

## 8. 경기 배당률

### GET /odds

경기별 프리게임 배당률 (여러 북메이커)

**업데이트 주기**: 30분

```bash
curl "https://statpal.io/api/v1/nba/odds?access_key=YOUR_KEY"
```

**응답 구조**:
```json
{
  "odds": {
    "sport": "basketball",
    "category": {
      "id": "2545",
      "name": "USA: NBA",
      "matches": {
        "match": [
          {
            "id": "1012269",
            "date": "12.12.2025",
            "time": "01:00",
            "status": "Not Started",
            "home": { "id": "2692", "name": "Houston Rockets" },
            "away": { "id": "2670", "name": "Los Angeles Clippers" },
            "odds": {
              "ts": "1765446769",
              "type": [
                {
                  "id": "1500",
                  "value": "3Way Result",
                  "bookmaker": [
                    {
                      "id": "1516",
                      "name": "Marathon",
                      "odd": [
                        { "name": "Home", "value": "1.25" },
                        { "name": "Draw", "value": "15.25" },
                        { "name": "Away", "value": "4.40" }
                      ]
                    }
                  ]
                }
              ]
            }
          }
        ]
      }
    }
  }
}
```

---

## 공통 필드 설명

### Match 상태 (status)
- `Not Started`: 경기 전
- `Finished`: 경기 종료
- `After Over Time`: 연장전 후 종료
- `Live`: 진행 중

### 날짜/시간 형식
- `date`: `DD.MM.YYYY` (예: `12.12.2025`)
- `time`: `HH:MM` (24시간 형식, UTC 기준으로 추정)

### 팀 ID
각 팀은 고유 `id`를 가지며, 이는 모든 엔드포인트에서 일관됨
---
name: statpal-api
description: "StatPal NBA 스포츠 데이터 API 사용 가이드. NBA 라이브 스코어, 경기 일정, 순위, 팀 로스터, 선수 통계, 부상 정보, 배당률 조회 시 사용. API 인증, Rate limiting, 에러 처리, 응답 파싱 방법 포함. 프로젝트에서 StatPal API를 호출하거나 데이터를 수집할 때 참조."
---

# StatPal NBA API 스킬

## Quick Reference

| 엔드포인트 | 용도 | 업데이트 주기 |
|-----------|------|--------------|
| `/v1/nba/livescores` | 라이브 스코어 | 15초 |
| `/v1/nba/daily/{offset}` | 최근/예정 경기 | 12시간 |
| `/v1/nba/season-schedule` | 시즌 전체 일정 | 1시간 |
| `/v1/nba/standings` | 순위표 | 1시간 |
| `/v1/nba/rosters/{team}` | 팀 로스터 | 1시간 |
| `/v1/nba/team-stats/{team}` | 팀/선수 통계 | 1시간 |
| `/v1/nba/injuries/{team}` | 부상/결장 정보 | 1시간 |
| `/v1/nba/odds` | 경기 배당률 | 30분 |

**상세 문서**: [references/endpoints.md](references/endpoints.md)

---

## 인증

```python
import requests
import os

BASE_URL = "https://statpal.io/api/v1/nba"
ACCESS_KEY = os.environ.get("STATPAL_ACCESS_KEY")

response = requests.get(
    f"{BASE_URL}/livescores",
    params={"access_key": ACCESS_KEY}
)
```

**주의**: `access_key`는 쿼리 파라미터로 전달 (헤더 아님)

---

## 팀 약어 (team_abbreviation)

로스터, 통계, 부상 조회 시 필요:

```
atl  bos  cha  chi  cle  dal  den  det
gs   hou  ind  lac  lal  mem  mia  mil
min  nj   no   ny   okc  orl  phi  phx
por  sa   sac  tor  utah wsh
```

---

## Rate Limits

| 엔드포인트 타입 | 권장 호출 간격 |
|----------------|---------------|
| Live/Play-by-play | 15초 이상 |
| 기타 엔드포인트 | 분당 10회 이하 |

**Rate limit 에러 시**: Exponential backoff 적용

---

## 에러 처리

```python
response = requests.get(url, params=params)

if response.status_code == 200:
    data = response.json()
elif response.status_code == 401:
    raise Exception("Invalid access_key")
elif response.status_code == 429:
    time.sleep(backoff_seconds)  # Rate limited
elif response.status_code == 404:
    raise Exception("Resource not found")
```

| 코드 | 의미 | 조치 |
|------|------|------|
| 400 | 잘못된 파라미터 | 요청 형식 확인 |
| 401 | 인증 실패 | access_key 확인 |
| 404 | 리소스 없음 | 엔드포인트/파라미터 확인 |
| 429 | Rate limited | 대기 후 재시도 |
| 500 | 서버 오류 | 잠시 후 재시도 |

---

## 응답 파싱 예시

### 라이브 스코어
```python
data = response.json()
matches = data["livescores"]["tournament"]["match"]
for match in matches:
    home = match["home"]["name"]
    away = match["away"]["name"]
    home_score = match["home"]["totalscore"]
    away_score = match["away"]["totalscore"]
```

### 부상 정보
```python
data = response.json()
injuries = data["team"]["report"]
for injury in injuries:
    player = injury["player_name"]
    status = injury["status"]
    description = injury["description"]
```

---

## 상세 문서

- **엔드포인트 상세**: [references/endpoints.md](references/endpoints.md) - 전체 API 명세
- **응답 스키마**: [references/response-schemas.md](references/response-schemas.md) - JSON 응답 구조
# 배트맨 프로토 승부식 데이터

배트맨(betman.co.kr)의 프로토 승부식에서 NBA 승패 배당, 배당 변경 이력, 결과를 가져온다.
PRD 5장 A를 위한 데이터다. 2026-11-10과 11-11에 회차 250140(개편 전)과 260133(개편 후)을 받아 확인했다.

- 코드: `src/betman/parser.py` (풀어내기), `src/betman/client.py` (받아오기), `src/betman/loader.py` (저장)
- 테스트용 샘플: `tests/fixtures/betman/` (실제 응답을 줄인 것)

## 지켜야 할 것

배트맨 이용약관(2025.12.24 시행)과 운영정책(2026.07.21 시행)에는 자동 수집을 직접 금지하는 조항이 없다.
다만 다음 두 조항 때문에 아래 규칙을 지킨다.

- 제13조 ⑧항 6호 "서비스에 위해를 가하거나 고의로 방해하는 행위" 금지
- 제13조 ⑧항 7호 "본 서비스를 통해 얻은 정보를 공단의 사전 승낙 없이 서비스 이용 외의 목적으로 복제하거나, 이를 출판 및 방송 등에 사용하거나, 제 3자에게 제공하는 행위" 금지

규칙:

- 요청은 20초에 한 번 이하로 보낸다. 차단되면 멈춘다. 몇 분 사이 20번쯤 요청했을 때 차단된 적이 있다.
- 받은 응답은 `data/raw/betman/`에 저장하고 같은 회차를 다시 요청하지 않는다.
- 로그인 정보를 쓰지 않는다. 로그인 없이 볼 수 있는 화면의 데이터만 받는다.
- 배당 원본을 공개하거나 남에게 주지 않는다. 저장소를 공개로 바꿀 때는 `tests/fixtures/betman/`도 지운다.

## 요청

| 용도 | 주소 | 본문 |
|---|---|---|
| 판매 중인 회차 목록 | `POST /buyPsblGame/inqCacheBuyAbleGameInfoList.do` | `{"_sbmInfo":{"_sbmInfo":{"debugMode":"false"}}}` |
| 회차 상세 | `POST /buyPsblGame/gameInfoInq.do` | `{"gmId":"G101","gmTs":<회차>,"gameYear":"","_sbmInfo":{"_sbmInfo":{"debugMode":"false"}}}` |

- 헤더: `Content-Type: application/json; charset=UTF-8`, `X-Requested-With: XMLHttpRequest`, `Origin`, `Referer`, 브라우저 형태의 `User-Agent`.
  `User-Agent`가 `Mozilla/5.0`뿐이면 연결이 끊기는 경우가 있었다.
- `gmId`가 `G101`인 것이 프로토 승부식이다.
- 회차 번호 `gmTs`는 `YY0NNN`이다. 250140은 2025년 140회차.
- 목록 응답의 `protoGames[]`에 판매 중인 회차가 들어 있다. 판매 중인 회차가 없으면 비어 있다.
- 과거 회차도 같은 상세 요청으로 조회된다. 2014년 무렵부터 있다.

## 회차 상세 응답

`compSchedules.keys`가 열 이름이고 `compSchedules.datas`가 행이다. 한 경기가 게임 유형별로 여러 행으로 나온다.

| 열 | 뜻 |
|---|---|
| `leagueCode` | `BK002`가 NBA |
| `handi` | 게임 유형 코드. 아래 표 참고 |
| `matchSeq` | 회차 안의 경기 번호. 행마다 다르다 |
| `homeId`, `awayId` | 팀 영문 약어 (`BOS`, `NY`, `GS`, `PHO`, `UTA`, `WAS` 등). `src.teams.resolve_team_abbr`로 표준 약어로 바꾼다 |
| `winAllot`, `loseAllot` | 홈 승 배당, 원정 승 배당. NBA 승패는 `drawAllot`이 0이다 (무승부 없음) |
| `gameDate` | 경기 시작 시각 (epoch 밀리초) |
| `endDate` | 그 경기의 판매 마감 시각 (epoch 밀리초) |
| `sgl` | `"1"`이면 한경기구매 가능, `"0"`이면 조합으로만 구매 가능 |
| `gameResult` | `"0"` 홈 승, `"2"` 원정 승, 결과 전에는 `null` |
| `mchScore` | `"홈:원정"` 점수 (예: `"117:114"`). 결과 전에는 `null` |
| `protoStatus` | 결과가 나온 행은 `"4"`, 아직 안 나온 행은 `"3"`이었다 |
| `gameReject`, `buyReject` | 평소 `"0"`. 다른 값의 정확한 뜻은 확인하지 못했다 |

게임 유형 코드 (`handi`):

| 유형 | 2026년 4월 개편 전 | 개편 후 |
|---|---|---|
| 승패 | 0 | 21 |
| 핸디캡 | 2 | 23 |
| 언더오버 | 9 | 9 |
| 홀짝 | 5 | 27 |

개편 후에는 `betTypNm`에 유형 이름(`일반 승패` 등)이 들어 있다. 개편 전에는 비어 있다.

그 밖의 항목:

- `currentLottery.saleStartDate`, `saleEndDate`: 회차 판매 시작과 마감 (epoch 밀리초)
- `tooltipList[]`: 배당 변경 이력
  - `GM_SEQ`: `matchSeq`와 같다
  - `BCHG_W_ODDS`, `BCHG_L_ODDS`: 변경 전 홈 승, 원정 승 배당에 100을 곱한 값
  - `ACHG_W_ODDS`, `ACHG_L_ODDS`: 변경 후 값
  - `CHG_DTM`: 변경 시각. `YYYYMMDDHHMMSS` 뒤에 마이크로초 6자리가 붙은 한국 시간

배당은 판매 중에 자주 바뀐다. 회차 250140의 보스턴-디트로이트 경기는 홈 승 2.11로 시작해 2025-11-26 20:15(한국 시간)에 1.84가 됐다.
이 회차에서 이력이 있는 148줄 모두 마지막 변경 후 값이 응답의 현재 배당과 일치했다.

## 이 프로젝트에서 저장하는 값

`parse_round`는 NBA 승패 행만 남긴다 (PRD 6장).

| 값 | 뜻 |
|---|---|
| `result` | `"home"` 홈 승, `"away"` 원정 승, `None` 결과 전, `"void"` 그 밖 |
| `single_allowed` | 한경기구매 가능 여부 |
| 시각 | 모두 UTC로 바꿔 저장한다 |

`"void"`가 되는 경우:

- `gameResult`가 `"0"`, `"2"`가 아닌 값일 때
- `gameReject`나 `buyReject`가 `"0"`이 아닐 때. 이 값의 정확한 뜻을 확인하지 못해서, 걸 수 있었던 경기로 잘못 세지 않도록 제외하는 쪽을 택했다.

승패 행으로 인정하는 조건 (`_is_moneyline`):

- 개편 후(`betTypNm`이 있는 행): `betTypNm`이 `일반 승패`이고 `handi`가 21
- 개편 전(`betTypNm`이 비어 있는 행): `handi`가 0
- 두 경우 모두 무승부 배당(`drawAllot`)과 핸디캡 값(`winHandi`, `loseHandi`)이 0이어야 한다.
  개편 후에는 코드 0이 다른 게임 유형(승N패 등)에 쓰이기 때문에 코드만으로 고르지 않는다.

이미 저장한 줄이 나중에 취소된 경우:

- 회차를 다시 받았을 때 그 줄의 배당이 0이거나 줄이 사라졌으면, 저장된 줄의 `result`를 `"void"`로 바꾼다.
- 결과가 이미 들어간 줄은 건드리지 않는다. 행이 하나도 없는 응답으로는 바꾸지 않는다.

배당 이력 (`proto_odds_snapshots`)의 한계:

- `opening`의 시각은 회차 판매 시작 시각이다. 한 회차가 여러 날의 경기를 담고 있어서, 늦게 열린 경기는 실제로는 그 시각에 살 수 없었을 수 있다. 검증에서는 각 줄의 판매 마감(`sale_end_utc`) 이전이면서 경기 전날 저녁인 시점의 배당을 쓰고, `opening` 시각은 대략의 값으로만 본다.
- 변경 이력이 이어지지 않는 줄(앞 변경의 변경 후 값과 다음 변경의 변경 전 값이 다르거나, 마지막 변경 후 값이 현재 배당과 다른 경우)은 수를 세어 보고한다. 그런 줄의 시점별 배당은 믿을 수 없다.

요청 간격:

- 재시도를 포함한 모든 요청이 20초 간격을 지킨다.
- 과거 회차 수집과 저녁 수집을 동시에 돌려도 `data/raw/betman/.last_request` 파일로 간격을 함께 지킨다.

건너뛰는 행 (수를 세어 보고한다):

- `unknown_team`: NBA 30개 팀이 아닌 팀 (올스타전 등)
- `no_odds`: 배당이 0인 행
- `no_time`: 경기 시작 시각이나 판매 마감 시각이 없는 행
- `duplicate`: 한 경기에 승패 행이 둘 이상일 때 두 번째부터

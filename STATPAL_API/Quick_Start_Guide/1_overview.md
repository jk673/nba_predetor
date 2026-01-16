
---

# StatPal API Documentation (Export) — v2.0.0

StatPal Sports Data API의 통합 문서입니다. 라이브 스코어, 순위, 선수 스탯, 배당 등 다양한 데이터를 빠르게 연동할 수 있습니다.

- **인증 방식**: API Key를 쿼리 파라미터 `access_key`로 전달
- **Soccer**: v2 엔드포인트 사용
- **그 외 종목(NFL/NBA/MLB/NHL 등)**: v1 엔드포인트 사용

---

## 🔐 Authentication

API 호출 시 `access_key`를 쿼리 파라미터로 포함합니다.

- **Parameter name**: `access_key`
- **Example key format (uuid4)**: `b5b07a3f-b019-4a18-8969-6045169feda9`

### Example

- `?access_key=123`

curl 예시:

- `curl "https://statpal.io/api/v2/soccer/matches/live?access_key=YOUR_ACCESS_KEY"`

---

## 📘 Overview (Docs)

- 문서: https://statpal.io/docs/#/#-overview  
- Quick Start: https://statpal.io/quick-start-tutorial/

---

## 🏁 Trying out the API (Interactive Docs & Browser Testing)

StatPal 문서는 **인터랙티브**로 제공되며 브라우저에서 바로 테스트할 수 있습니다.

- 문서 내에서 **demo key**로 제한된 테스트 가능
- 응답 예시 확인, 스키마 확인, 파라미터 변경, 브라우저 실행 가능
- 컬렉션을 도구(Postman 등)로 가져와 테스트 가능

### Demo key (limited)

- `b5b07a3f-b019-4a18-8969-6045169feda9`

---

## 🧰 Cross-Origin Resource Sharing (CORS)

- **CORS 활성화**: 어떤 origin에서든 요청 가능

### Important notes

- 프로덕션에서는 **access key 보안을 위해 서버 사이드 호출 권장**
- 클라이언트(브라우저)에서 직접 호출해야 한다면:
  - StatPal에 연락하여 **웹사이트 도메인 whitelist** 권장  
  - 공개 노출 시 과금/한도 및 키 유출 리스크 고려

---

## ⚙️ Versioning & Base URLs

요청 URL에 버전 경로를 포함합니다.

- **v2**: Soccer (신규 기능/개선된 스키마)
- **v1**: Soccer 제외 대부분의 종목 + 레거시 soccer 일부

### Examples

- Soccer (v2): https://statpal.io/api/v2/soccer/...
- NFL (v1): https://statpal.io/api/v1/nfl/...

---

## ⏱️ Rate limits, caching & best practices

- Live / Play-by-play 계열은 자주 업데이트됨 (보통 약 **15초 주기**)
- 업데이트 주기보다 더 빠르게 폴링하면 **rate limit**에 걸릴 수 있음
- 변동이 적은 데이터(순위/역사 데이터)는 **캐싱** 권장

---

## ⚠️ Image & Trademark Disclaimer

- **이미지 요청은 무료**이며 일일 쿼터에 포함되지 않지만 **rate limiting**은 적용됨
- 클라이언트에서 사용 시:
  - 이미지 다운로드 후 **자체 서버/CDN 호스팅 권장** (rate limit 회피 목적)

### IP / Trademark 고지

- StatPal은 API로 제공되는 로고/이미지/상표의 IP를 소유하지 않음
- 사용자는 제3자(리그/클럽/선수/사진가 등)의 권리 및 라이선스를 준수해야 함
- StatPal은 API에 포함된 조직/브랜드와 제휴/후원/승인 관계가 아님

---

## 🛠️ Error handling & troubleshooting

실패 시 HTTP status code 및 에러 payload의 `code` / `error` 필드를 확인합니다.

### Common responses

- **400**: Invalid Parameters — 잘못되었거나 누락된 파라미터
- **401**: Unauthorized — access_key 누락/오류 또는 invalid sport
- **404**: Resource Not Found — 리소스 없음
- **429**: Too many requests — rate limited
- **500**: Internal server error — 서버 내부 오류

---

## 📣 Support & Contact

- Email: [support@statpal.io](mailto:support@statpal.io)
- Subscription: Cancel your subscription anytime by contacting us at [support@statpal.io](mailto:support@statpal.io)
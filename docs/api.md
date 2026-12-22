# 팜잇(FarmIt) API 명세서

| 항목 | 내용 |
|---|---|
| 버전 | 0.1 (초안) |
| 작성일 | 2026-10-31 |
| 서버 | Django (REST), 세션 인증 |

- **1주차 API**(회원·코드·가격)는 요청·응답까지 확정했다. 나머지는 3절 목록에 주소만 두고 해당 주차에 상세화한다.
- 화면 ID(SCR)는 `docs/screens.md`, 요구사항 ID(REQ)는 `docs/requirements.md`, 테이블은 `docs/erd.md` 기준이다.

---

## 1. 공통 규칙

### 1.1 기본

| 항목 | 규칙 |
|---|---|
| 기본 주소 | `/api` (Vue와 같은 도메인. 개발 중에는 Vite 프록시가 `/api`를 Django로 넘김) |
| 형식 | 요청·응답 모두 JSON, UTF-8. 헤더 `Content-Type: application/json` |
| 이름 규칙 | 필드는 `snake_case`, 주소는 소문자 복수형 명사 (`/api/markets`) |
| 날짜 | `YYYY-MM-DD` (예: `2026-11-02`) |
| 일시 | ISO 8601, 한국 시간 (예: `2026-11-02T09:20:00+09:00`) |
| 가격 | 원/kg, 숫자. 소수 첫째 자리까지 (예: `3507.0`) |
| 물량 | kg, 숫자 |
| 빈 값 | 값이 없으면 `null`. 결과가 없으면 빈 배열 `[]` (오류 아님) |

### 1.2 응답 모양

성공과 실패의 모양을 다르게 해서, 프론트는 HTTP 상태 코드만 보고 어느 쪽인지 판단한다.

**성공**
```json
{
  "data": { },
  "meta": { }
}
```
- `data`: 실제 결과. 단건은 객체, 목록은 배열
- `meta`: 목록의 개수·페이지, 데이터 기준 시각 등 부가 정보. 없으면 생략

**실패**
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "입력값을 확인해 주세요.",
    "details": {
      "username": ["이미 사용 중인 아이디입니다."]
    }
  }
}
```
- `code`: 프론트가 분기에 쓰는 고정 문자열 (1.5절). **message 문구로 분기하지 않는다.**
- `message`: 사용자에게 그대로 보여 줘도 되는 한국어 문장
- `details`: 입력값 오류일 때만. 필드 이름 → 오류 문장 목록

**예외 — `GET /api/health`** (인증 없음): 서버·DB 상태 확인용이라 `data`로 감싸지 않는다.
정상이면 `200 {"status": "ok"}`, DB에 연결하지 못하면 `503 SERVICE_UNAVAILABLE`(위 실패 모양).

### 1.3 목록·페이지

목록 API 중 길어질 수 있는 것(판매 기록, 알림, 검색 등)은 페이지를 나눈다.

| 쿼리 | 기본값 | 설명 |
|---|---|---|
| `page` | 1 | 페이지 번호 |
| `size` | 20 | 한 페이지 개수 (최대 100) |

```json
"meta": { "page": 1, "size": 20, "total": 57 }
```

### 1.4 인증 (세션)

Django 세션을 쓴다. 로그인하면 서버가 쿠키를 내려 주고, 이후 요청에 브라우저가 자동으로 붙인다.

| 쿠키 | 용도 | 속성 |
|---|---|---|
| `sessionid` | 로그인 상태 | HttpOnly, Secure(배포), SameSite=Lax, 2주 유지 |
| `csrftoken` | 위조 요청 방지 | JS에서 읽을 수 있음 |

**CSRF 규칙**
1. 앱이 처음 뜰 때 `GET /api/auth/csrf`를 한 번 호출해 `csrftoken` 쿠키를 받는다.
2. `POST`·`PATCH`·`DELETE` 요청에는 헤더 `X-CSRFToken: <csrftoken 값>`을 붙인다. (axios 설정 `xsrfCookieName: 'csrftoken'`, `xsrfHeaderName: 'X-CSRFToken'`, `withCredentials: true`)
3. 빠지면 `403 CSRF_FAILED`.

**접근 표시**: 아래 표의 `인증` 열
- `전체`: 로그인 없이 가능
- `회원`: 로그인 필요. 안 되어 있으면 `401 NOT_AUTHENTICATED` → 프론트는 로그인 화면(SCR-001)으로 이동

### 1.5 상태 코드와 오류 코드

**상태 코드는 "무슨 종류의 결과인가", 오류 코드는 "정확히 무엇 때문인가"**를 나타낸다.

#### 성공 (2xx)

| 상태 | 의미 | 쓰는 곳 | 프론트 처리 |
|---|---|---|---|
| `200 OK` | 조회·수정 성공 | GET, PATCH, 로그인 | `data` 사용 |
| `201 Created` | 새로 만들어짐 | 회원가입, 판매 기록 추가 | `data`(만든 것) 사용 |
| `204 No Content` | 성공, 돌려줄 내용 없음 | 로그아웃, 삭제, CSRF 발급 | 본문 없음 |

#### 사용자 쪽 문제 (4xx) — 요청을 고치면 해결됨

| 상태 | 오류 코드 | 의미 | 예시 | 프론트 처리 |
|---|---|---|---|---|
| `400` | `VALIDATION_ERROR` | 입력값이 형식·규칙에 안 맞음 | 비밀번호 8자 미만, 날짜 형식 틀림, `from`이 `to`보다 늦음 | `details`를 각 입력칸 아래에 표시 |
| `400` | `INVALID_PARAMETER` | 쿼리 값이 허용 범위 밖 | `unit=year`, `size=500` | 개발 중 버그로 보고 수정 |
| `401` | `NOT_AUTHENTICATED` | 로그인 안 됨 또는 세션 만료 | 회원 API를 비로그인으로 호출 | 로그인 화면으로 이동 |
| `401` | `INVALID_CREDENTIALS` | 아이디·비밀번호 불일치 | 로그인 실패 | "아이디 또는 비밀번호가 맞지 않습니다" (어느 쪽이 틀렸는지 알려 주지 않음) |
| `403` | `CSRF_FAILED` | CSRF 토큰 없음·불일치 | 헤더 누락 | `/api/auth/csrf` 다시 호출 후 한 번 재시도. 그 사이 로그아웃·재로그인했으면 재시도하지 않는다 |
| `403` | `FORBIDDEN` | 로그인은 했지만 권한 없음 | 남의 판매 기록 수정 | 안내 문구 |
| `403` | `ACCOUNT_SUSPENDED` | 이용이 정지된 회원 (비밀번호가 맞을 때만) | 정지된 회원의 로그인 | 안내 문구 |
| `404` | `NOT_FOUND` | 대상이 없음 | 없는 시장 코드, 지워진 판매 기록 | 안내 문구 또는 오류 화면(SCR-017) |
| `405` | `METHOD_NOT_ALLOWED` | 그 주소에서 허용하지 않는 HTTP 메서드 | 로그인 주소를 GET으로 호출 | 개발 중 버그로 보고 수정 |
| `409` | `DUPLICATE_USERNAME` | 이미 있는 아이디 | 회원가입 | 아이디 칸에 표시 |
| `409` | `CONFLICT` | 이미 처리된 상태와 충돌 | 같은 기록 두 번 저장 | 목록 새로고침 |
| `409` | `ADMIN_MEMBER` | 관리자·슈퍼유저 계정은 정지·해제할 수 없음 | 관리자를 정지 | 안내 문구 |
| `415` | `UNSUPPORTED_MEDIA_TYPE` | 본문이 JSON이 아님 | `Content-Type`이 `text/plain` | 개발 중 버그로 보고 수정 |
| `429` | `TOO_MANY_LOGIN_ATTEMPTS` | 로그인 5회 연속 실패 → 10분 잠금 | 로그인 | `retry_after_seconds`만큼 기다리라고 안내 |
| `429` | `CHAT_DAILY_LIMIT` | 오늘 채팅 질문 20회 초과 (REQ-NFR-008) | 채팅·증상 진단 | "내일 다시 이용" 안내 (SCR-017) |
| `429` | `RATE_LIMITED` | 짧은 시간에 요청이 너무 많음 | 같은 API 연속 호출 | `retry_after_seconds` 후 재시도 |

#### 서버 쪽 문제 (5xx) — 요청은 맞고, 우리 쪽 또는 외부 문제

| 상태 | 오류 코드 | 의미 | 예시 | 프론트 처리 |
|---|---|---|---|---|
| `500` | `INTERNAL_ERROR` | 예상하지 못한 서버 오류 | 코드 버그 | "잠시 후 다시 시도" + 서버 로그 확인 |
| `502` | `UPSTREAM_ERROR` | 외부 서비스가 오류를 돌려줌 | LLM API 오류 | "잠시 후 다시 시도" |
| `503` | `DATA_NOT_READY` | 필요한 데이터가 아직 준비되지 않음 | 이번 주 예측 작업 전, 오늘 경매 수집 전 | "데이터 준비 중" 안내 (일시적) |
| `503` | `SERVICE_UNAVAILABLE` | 점검·과부하 | 배포 중 | 점검 안내 |
| `504` | `UPSTREAM_TIMEOUT` | 외부 서비스가 제때 응답하지 않음 | LLM 응답 지연 | 재시도 버튼 |

#### 헷갈리기 쉬운 구분

| 상황 | 응답 | 이유 |
|---|---|---|
| 조건에 맞는 가격 데이터가 없음 (그날 거래 없음) | `200` + `data: []` | 정상적인 "결과 없음" |
| 품목 ID 자체가 없음 | `404 NOT_FOUND` | 대상이 존재하지 않음 |
| 예측 대상이 아닌 품목(`is_forecast` false)으로 예측 요청 | `200` + `forecast_available: false` | 정상 동작. 시장 비교만 제공 (REQ-REC-003) |
| 이번 주 예측 작업이 아직 안 돎 | `503 DATA_NOT_READY` | 원래 있어야 하는데 일시적으로 없음 |
| 로그인 안 함 | `401` | 누구인지 모름 |
| 로그인했지만 남의 데이터 | `403` (또는 존재를 숨기려면 `404`) | 누구인지 알지만 권한 없음. 판매 기록은 `404`로 응답해 존재 여부를 숨긴다 |
| 형식은 맞는데 값이 틀림 (`from > to`) | `400 VALIDATION_ERROR` | 사용자가 고칠 수 있음 |

표에 없는 4xx(예: 406)는 원래 상태 코드를 유지하고 오류 코드는 `VALIDATION_ERROR`로 보낸다.

`429` 응답에는 `details.retry_after_seconds`를 넣고, HTTP 헤더 `Retry-After`도 같이 보낸다.

---

## 2. 1주차 API

### 2.1 인증·회원

#### `GET /api/auth/csrf` — CSRF 쿠키 발급
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | 앱 시작 시 | REQ-NFR-004 |

- 응답: `204` + `Set-Cookie: csrftoken=...`

---

#### `GET /api/auth/check-username` — 아이디 중복 확인
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-002 | REQ-USR-001 |

| 쿼리 | 필수 | 설명 |
|---|---|---|
| `username` | O | 확인할 아이디 |

**200**
```json
{ "data": { "username": "farmer01", "available": false } }
```
- 사용 중이어도 오류가 아니라 `available: false`로 응답한다.
- 아이디 규칙 위반이면 `400 VALIDATION_ERROR`

---

#### `POST /api/auth/signup` — 회원가입
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-002 | REQ-USR-001, 003, REQ-NFR-006 |

**요청**
```json
{
  "username": "farmer01",
  "email": "farmer01@example.com",
  "password": "apple2026!",
  "password_confirm": "apple2026!",
  "sido": "충청북도",
  "sigungu": "충주시",
  "interest_item_ids": [1, 7],
  "agree_terms": true,
  "agree_privacy": true
}
```

| 필드 | 필수 | 규칙 |
|---|---|---|
| `username` | O | 영문 소문자·숫자 4~20자 |
| `email` | O | 이메일 형식. 대소문자 구분 없이 하나에 계정 하나 (겹치면 `400`). 소문자로 저장. **인증번호로 확인을 마친 이메일만** 받는다 (아래 `POST /api/auth/email-code`) |
| `password` | O | 8자 이상, 영문·숫자 포함 |
| `password_confirm` | O | `password`와 같아야 함 |
| `sido`, `sigungu` | O | 시군 단위까지 |
| `interest_item_ids` | X | 품목 ID 목록 (최대 5개) |
| `agree_terms`, `agree_privacy` | O | 둘 다 `true` |

**201** — 가입과 동시에 로그인 처리 (`sessionid` 쿠키 발급)
```json
{
  "data": {
    "id": 12,
    "username": "farmer01",
    "sido": "충청북도",
    "sigungu": "충주시",
    "interest_items": [
      { "item_id": 1, "name": "사과" },
      { "item_id": 7, "name": "배" }
    ]
  }
}
```

**오류**: `400 VALIDATION_ERROR`(규칙 위반·약관 미동의·없는 품목 ID), `400 EMAIL_NOT_VERIFIED`(이메일 인증 안 함·30분 지남), `409 DUPLICATE_USERNAME`

---

#### `POST /api/auth/login` — 로그인
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-001 | REQ-USR-002 |

**요청**
```json
{ "username": "farmer01", "password": "apple2026!" }
```

**200** — `sessionid` 쿠키 발급. `data`는 `GET /api/users/me`와 같은 모양

**오류**
- `401 INVALID_CREDENTIALS`
- `403 ACCOUNT_SUSPENDED` — 이용이 정지된 회원(REQ-OPS-004). 비밀번호가 맞을 때만 이 오류고, 틀리면 `401`이다
- `429 TOO_MANY_LOGIN_ATTEMPTS` — 같은 아이디로 5회 연속 실패 시 10분
```json
{
  "error": {
    "code": "TOO_MANY_LOGIN_ATTEMPTS",
    "message": "로그인 시도가 너무 많습니다. 10분 후 다시 시도해 주세요.",
    "details": { "retry_after_seconds": 600 }
  }
}
```

---

#### `POST /api/auth/email-code` — 이메일 인증번호 보내기
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-002 회원가입, SCR-015 내 정보(이메일 등록·변경) | REQ-USR-001 |

**요청** `{ "email": "farmer01@example.com" }`

**204** — 6자리 숫자를 메일로 보낸다. 유효 5분. 서버 캐시에만 두고 DB에는 저장하지 않는다.
- 같은 이메일은 1분에 한 번 (`429 EMAIL_CODE_COOLDOWN`), 1시간에 5번까지 (`429 TOO_MANY_EMAIL_CODES`). 접속 주소별로도 1시간에 30회 (`429`, 환경변수 `EMAIL_CODE_RATE`).
- 새 번호를 받으면 이전에 한 인증은 무효가 된다.

**오류**: `400 VALIDATION_ERROR` (이메일 형식, 이미 다른 회원이 쓰는 이메일), `429`

---

#### `POST /api/auth/email-code/verify` — 이메일 인증번호 확인
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-002, SCR-015 | REQ-USR-001 |

**요청** `{ "email": "farmer01@example.com", "code": "123456" }`

**204** — 인증됨. **30분 안에** 그 이메일로 가입(`POST /api/auth/signup`)이나 내 정보 수정(`PATCH /api/users/me`)을 마쳐야 하고, 한 번 쓰면 다시 인증해야 한다.

**오류**: `400 INVALID_EMAIL_CODE` (번호가 다름), `400 EMAIL_CODE_EXPIRED` (5분 지남, 또는 5번 틀려서 번호가 지워짐 → 다시 받기), `400 VALIDATION_ERROR` (6자리 숫자가 아님), `429`

---

#### `POST /api/auth/find-username` — 아이디 찾기
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | 로그인 화면의 '아이디 찾기' | REQ-USR-002 |

**요청** `{ "email": "farmer01@example.com" }`

**204** — 가입된 이메일이면 아이디를 메일로 보낸다. **가입 여부와 상관없이 같은 204**로 답한다 (이메일이 가입됐는지 알아내지 못하게). 화면에는 아이디를 보여 주지 않는다.
- 같은 이메일은 1시간에 3통까지만 보낸다 (초과해도 204, 메일만 안 간다). 접속 주소별로도 1시간에 10회 (`429`, 환경변수 `ACCOUNT_RECOVERY_RATE`).

**오류**: `400 VALIDATION_ERROR` (이메일 형식), `429`

---

#### `POST /api/auth/password-reset` — 비밀번호 재설정 요청
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | 로그인 화면의 '비밀번호 찾기' | REQ-USR-002 |

**요청** `{ "email": "farmer01@example.com" }`

**204** — 가입된 이메일이면 `{FRONTEND_BASE_URL}/password-reset/confirm?uid=...&token=...` 링크를 메일로 보낸다. 유효 30분, 한 번 쓰거나 비밀번호가 바뀌면 무효. 가입 여부와 상관없이 같은 204이고, 횟수 제한은 아이디 찾기와 같다.

**오류**: `400 VALIDATION_ERROR`, `429`

---

#### `POST /api/auth/password-reset/confirm` — 비밀번호 재설정
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | 메일 링크로 여는 재설정 화면 | REQ-USR-002 |

**요청** `{ "uid": "...", "token": "...", "new_password": "apple2026!", "new_password_confirm": "apple2026!" }` — 비밀번호 규칙은 가입과 같다.

**204** — 비밀번호를 바꾼다. 걸려 있던 로그인 잠금도 풀린다. 자동 로그인은 하지 않는다.

**오류**: `400 VALIDATION_ERROR`, `400 INVALID_RESET_TOKEN` (만료·이미 사용·변조), `429`

---

#### `POST /api/auth/logout` — 로그아웃
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 | SCR-015 | REQ-USR-002 |

- 응답: `204`. 세션 삭제
- 이미 로그아웃 상태여도 `204` (결과가 같으므로 오류로 보지 않음)

---

#### `GET /api/users/me` — 내 정보 (로그인 상태 확인 겸용)
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 | SCR-003, SCR-015, 앱 시작 시 | REQ-USR-003 |

**200**
```json
{
  "data": {
    "id": 12,
    "username": "farmer01",
    "email": "farmer01@example.com",
    "sido": "충청북도",
    "sigungu": "충주시",
    "interest_items": [{ "item_id": 1, "name": "사과" }],
    "interest_markets": [{ "market_id": "110001", "name": "서울가락" }],
    "transport_cost_per_km": 1500,
    "storage_cost_per_week": 3000,
    "loss_rate": 0.0,
    "chat_remaining_today": 20,
    "is_staff": false
  }
}
```
- `is_staff`: 관리자인지 (2026-12-22 추가). 화면이 관리자 메뉴를 보일지 정할 때만 쓰고, 권한은 각 API가 확인한다. 가입 응답에는 없다.
- 앱 시작 시 호출해서 `200`이면 로그인 상태, `401`이면 비로그인으로 판단한다.
- `interest_markets`: 관심 시장. 시장 선택 상자의 ★나 내 정보(SCR-015)의 관심 시장 고르기로 넣고 빼며 목록 맨 위에 보여 준다 (`docs/screens.md` 1절). 가입 응답(`POST /api/auth/signup`)에는 없다.
- `chat_remaining_today`: 오늘(한국 시간) 남은 채팅 질문 수 = 하루 한도(20) − 오늘 보낸 질문 수 (REQ-NFR-008). 관리자(Django `is_staff`, 테스트·시연용)는 한도가 없어 `null`이고, 채팅 SSE의 `remaining_today`·증상 진단의 `meta.remaining_today`도 `null`이다.

---

#### `PATCH /api/users/me` — 내 정보 수정
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 | SCR-015 | REQ-USR-003 |

**요청** — 바꿀 필드만 보낸다
```json
{
  "sigungu": "청주시",
  "interest_item_ids": [1],
  "interest_market_ids": ["110001"],
  "transport_cost_per_km": 1800,
  "loss_rate": 2.5
}
```

| 필드 | 규칙 |
|---|---|
| `email` | 이메일 형식, 다른 회원이 쓰는 이메일이면 400. 이메일이 없는 옛 회원은 여기서 등록한다. 바꾸거나 처음 등록할 때는 인증번호 확인이 먼저다 (`400 EMAIL_NOT_VERIFIED`). 지금 이메일을 그대로 보내는 건 괜찮다 |
| `interest_item_ids` | 품목 ID 목록 (최대 5개). 보낸 목록으로 통째로 바꾼다 (빈 목록 = 모두 해제) |
| `interest_market_ids` | 시장 ID 목록 (최대 5개). 보낸 목록으로 통째로 바꾼다 (빈 목록 = 모두 해제). 없는 시장이 있으면 400 |
| `transport_cost_per_km`, `storage_cost_per_week` | 0 이상 정수 |
| `loss_rate` | 0 이상 100 미만 (%) |

**200** — 수정 후의 내 정보 (`GET /api/users/me`와 같은 모양)

**오류**: `400 VALIDATION_ERROR`. 아이디(`username`)는 바꿀 수 없다.

---

#### `DELETE /api/users/me` — 회원 탈퇴
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 | SCR-015 | REQ-USR-004 |

**요청** — 실수 방지를 위해 비밀번호를 다시 받는다
```json
{ "password": "apple2026!" }
```

**204** — 계정과 개인 데이터(프로필, 관심 품목, 관심 시장, 판매 기록, 알림, 채팅)를 모두 삭제하고 세션 종료. 채팅 요청과 겹치면 먼저 시작한 쪽이 끝난 뒤 처리한다 (잠그는 순서는 회원 → 대화). 뒤에 온 질문은 `401`, 답변을 만드는 중이던 스트림은 `error`(`NOT_FOUND`)로 끝나고 아무것도 저장하지 않는다

**오류**: `401 INVALID_CREDENTIALS`(비밀번호 불일치)

---

### 2.2 코드

#### `GET /api/markets` — 시장 목록
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-003, 004, 005, 007 | REQ-PRC-001, REQ-NFR-010, REQ-HOM-001 |

| 쿼리 | 기본값 | 설명 |
|---|---|---|
| `q` | - | 이름 일부로 검색 (예: `천`). 일치하는 시장이 없으면 `200` + `data: []` |
| `collect` | `true` | `true`면 수집 대상 시장만 (전국 32곳, 2026-11-18부터 가락 포함 전부), `false`면 등록된 전체 시장. 그 밖의 값은 `400 INVALID_PARAMETER` |

**200**
```json
{
  "data": [
    { "market_id": "250001", "name": "대전오정", "sido": "대전광역시", "is_reference": false, "lat": 36.35876, "lng": 127.4066 },
    { "market_id": "250003", "name": "대전노은", "sido": "대전광역시", "is_reference": false, "lat": 36.36496, "lng": 127.32066 },
    { "market_id": "340101", "name": "천안", "sido": "충청남도", "is_reference": false, "lat": 36.8607, "lng": 127.14961 },
    { "market_id": "330101", "name": "청주", "sido": "충청북도", "is_reference": false, "lat": 36.64857, "lng": 127.46472 },
    { "market_id": "110001", "name": "서울가락", "sido": "서울특별시", "is_reference": true, "lat": 37.49327, "lng": 127.1112 }
  ]
}
```
- `lat`·`lng`: 시장 위도·경도(숫자). 홈의 도매시장 가격 지도가 쓴다 (2026-12-22 추가).

---

#### `GET /api/items` — 품목 목록·검색
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-002, 004, 005 | REQ-SRC-001 |

| 쿼리 | 기본값 | 설명 |
|---|---|---|
| `q` | - | 이름 일부로 검색 (예: `사`) |
| `forecast` | - | `true`면 가격 예측 제공 품목만 |

`forecast`가 `true`·`false`가 아니면 `400 INVALID_PARAMETER`. 일치하는 품목이 없으면 `200` + `data: []`.
숨김 품목(`item.is_hidden`, 이름이 `기타`인 품목)은 목록에 나오지 않는다. `GET /api/search?type=item`도 같다.

**200**
```json
{
  "data": [
    { "item_id": 1, "name": "사과", "category": "과일", "is_storable": true, "is_forecast": true, "forecast_weeks": 4 }
  ]
}
```
- `forecast_weeks`: 이번 주를 포함해 몇 주까지 가격을 예측하는지 (2026-12-21 추가). 가장 최근 기준 주 예측(`forecast`)의 최대 `horizon`이다. 품목마다 모델이 달라 2주·4주 등으로 다르다. 예측 품목이 아니거나 아직 예측이 없으면 `null`. 화면은 품목 선택 상자에 "가격 예측 4주"로 보여 준다.

---

### 2.3 가격

#### `GET /api/prices/daily` — 기간별 가격 추이 (정산 확정)
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-003, SCR-004 | REQ-PRC-001, 002, 005, REQ-HOM-001 |

| 쿼리 | 필수 | 기본값 | 설명 |
|---|---|---|---|
| `item_id` | O | | 품목 |
| `market_id` | O | | 시장 |
| `from` | X | 오늘 − 90일 | 시작일 |
| `to` | X | 어제 | 종료일 (정산은 다음 날 반영) |
| `unit` | X | `day` | `day`·`week`·`month` |
| `grade` | X | `ALL` | 등급. `ALL`은 전 등급 물량가중 평균 |
| `compare_last_year` | X | `false` | `true`면 전년 같은 기간 값을 함께 |

- 기간 제한: `day`·`week`·`month` 모두 최대 5년 (일수가 아니라 연으로 센다. `from`에 N년을 더한 날짜까지 허용). 넘으면 `400 VALIDATION_ERROR`

**200**
```json
{
  "data": [
    {
      "period": "2026-10-26",
      "avg_price": 3507.0,
      "min_price": 2100.0,
      "max_price": 5200.0,
      "volume_kg": 18420.0,
      "last_year_avg_price": 3980.0
    }
  ],
  "meta": {
    "item_id": 1,
    "market_id": "250001",
    "unit": "week",
    "grade": "ALL",
    "price_unit": "원/kg",
    "last_updated": "2026-11-01T06:10:00+09:00"
  }
}
```
- `period`: 일 단위는 그날, 주 단위는 그 주 월요일, 월 단위는 `YYYY-MM`
- 거래가 없는 날·주는 행을 만들지 않는다 (차트에서 끊어 표시)
- `last_year_avg_price`는 `compare_last_year=true`일 때만 포함
- `last_updated`: 마지막 정산 수집 시각 (`collect_log` 기준)

- 주·월 단위 `avg_price`는 물량가중 평균(Σ가격×물량 / Σ물량)이다. 전년 비교는 일 단위는 1년 전, 주 단위는 52주 전(같은 요일), 월 단위는 12개월 전과 맞추고, 전년 데이터가 없으면 `null`이다.
- `from`·`to`는 `YYYY-MM-DD`만 받고 2000-01-01~2100-12-31 범위여야 한다 (밖이면 `400 VALIDATION_ERROR`). 둘 다 그날을 포함한다.
- 가격은 소수 첫째 자리로 반올림해 돌려준다. `from`이 주·월 중간이면 첫 행의 `period`는 그 주 월요일·그 달 1일이고 집계는 `from` 이후 날짜만으로 한다.

**오류**: `404 NOT_FOUND`(없는 품목·시장), `400 VALIDATION_ERROR`(필수 값 없음, 날짜 형식, `from > to`, 기간 초과), `400 INVALID_PARAMETER`(`unit`·`compare_last_year` 값이 허용 범위 밖)

---

#### `GET /api/prices/compare` — 시장 간 비교
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-003, SCR-004 | REQ-PRC-003 |

| 쿼리 | 필수 | 기본값 | 설명 |
|---|---|---|---|
| `item_id` | O | | 품목 |
| `date` | X | 가장 최근 정산일 | 비교할 날짜 |
| `grade` | X | `ALL` | 등급 |

**200**
```json
{
  "data": [
    { "market_id": "250001", "market_name": "대전오정", "avg_price": 3507.0, "volume_kg": 2310.0 },
    { "market_id": "250003", "market_name": "대전노은", "avg_price": 3763.0, "volume_kg": 1820.0 },
    { "market_id": "340101", "market_name": "천안", "avg_price": null, "volume_kg": 0 },
    { "market_id": "330101", "market_name": "청주", "avg_price": 3673.0, "volume_kg": 2950.0 }
  ],
  "meta": { "item_id": 1, "date": "2026-10-30", "grade": "ALL", "price_unit": "원/kg" }
}
```
- 수집 대상 시장은 거래가 없어도 행을 넣고 `avg_price: null`로 둔다 (화면에서 "거래 없음" 표시).
- 수집 대상 시장 전체(전국 32곳, 가락 포함)를 `market_id` 순으로 넣는다 (2026-11-18 가락도 비교에 넣기로 바꿈).
- `date`를 생략했는데 그 품목·등급의 정산 데이터가 하나도 없으면 `200`, 모든 시장 `avg_price: null`, `meta.date: null`이다.

**오류**: `404 NOT_FOUND`(없는 품목), `400 VALIDATION_ERROR`(`item_id` 필수·숫자, `date` 형식)

---

#### `GET /api/prices/realtime` — 당일 경매 가격
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-003, SCR-004 | REQ-PRC-004, REQ-NFR-003 |

| 쿼리 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 |
| `market_id` | X | 없으면 수집 대상 시장(전국 32곳) 모두 |

**200**
```json
{
  "data": [
    {
      "market_id": "250001",
      "market_name": "대전오정",
      "trade_date": "2026-11-02",
      "avg_price": 3420.0,
      "min_price": 1900.0,
      "max_price": 5100.0,
      "volume_kg": 1240.0,
      "trade_count": 37,
      "last_auction_at": "2026-11-02T08:42:00+09:00",
      "status": "live",
      "prev_trade_date": "2026-10-31",
      "prev_avg_price": 3310.0
    }
  ],
  "meta": { "collected_at": "2026-11-02T09:05:00+09:00", "price_unit": "원/kg" }
}
```

| `status` | 의미 | 화면 표시 |
|---|---|---|
| `live` | 경매 시간(한국 시간 17시 전), 수집 중 | 마지막 낙찰이 1시간 안이면 "경매 중 · 12:35", 아니면 "08:42 낙찰" |
| `closed` | 오늘 경매 종료(17시 이후), 정산 전 | "오늘 경매 종료 · 확정 전" |
| `no_trade` | 오늘 이 시장에 거래 없음 | "오늘 거래 없음" |

- Flink가 채우는 `realtime_price`에서 읽는다 (K27). `trade_date`는 **정산일자**라 전날 오후 경매분도 포함한다 (`settle_price`와 같은 기준).
- `live`/`closed` 경계는 17시: 대부분 11시쯤 끝나지만 안동·광주각화·진주 등은 13시 넘어서도 낙찰이 있어 수집기가 17시까지 돈다 (00~12시 3분마다, 12~17시 30분마다. 2026-11-19 12시 → 17시: 12시 이후 낙찰이 당일 가격에서 빠져서).
- `live`는 "17시 전"이라는 뜻일 뿐, 그 시장의 경매가 진행 중인지는 알려 주지 않는다 (aT API에 경매 종료 신호가 없다). 화면은 `last_auction_at`으로 나눠 보여 준다: 최근 1시간 안이면 경매 중, 아니면 마지막 낙찰 시각만 (전날 저녁 낙찰이면 "어제 22:10 낙찰"). 가격 화면 표는 경매 중인 시장을 위로 올린다.
- `market_id`가 없으면 수집 대상 시장(`market.is_collect`)을 모두 돌려주고, 거래가 없는 시장도 `status: "no_trade"`, 가격 `null`, `volume_kg: 0`, `trade_count: 0`으로 넣는다. 가락도 수집 대상이라 넣는다. 홈은 모든 시장을 지도에 표시하고 거래가 있는 시장은 옆 목록에 비싼 순으로 보여 준다 (2026-12-22). 처음 고르는 시장은 회원의 관심 시장 → 회원과 같은 시도의 시장 → 거래량 1위 순으로 고른다 (화면에서 고름).
- `prev_trade_date`·`prev_avg_price`: 그 시장의 직전 거래일과 그날 확정 가격(`settle_price`, 전 등급 `ALL`). 오늘보다 앞선 14일 안에서 가장 늦은 날이며, 없으면 둘 다 `null`. 화면이 "직전 거래일 대비 ▲120원 (+3.6%)"을 계산한다 (2026-11-27 추가). 오늘 값은 확정 전이라 등락은 참고용이다.
- `meta.collected_at`: 오늘 정산일자로 끝난 마지막 수집 시각 (`collect_log`의 `at_auction`, 실패 제외).
- 다음 날 정산이 들어오면 확정 가격은 `/api/prices/daily`에서 본다 (REQ-PRC-004). 이 API에는 "확정" 상태가 없다.

**오류**: `400 VALIDATION_ERROR`(`item_id` 없음·숫자 아님), `404 NOT_FOUND`(없는 품목·시장), `503 DATA_NOT_READY`(오늘 정산일자로 끝난 수집이 아직 없음)

#### `GET /api/map-config` — 지도 설정
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-003 | REQ-PRC-003, REQ-PRC-004 |

**200**
```json
{ "data": { "naver_map_client_id": "abcd1234" } }
```
- 홈의 도매시장 가격 지도가 네이버 지도 스크립트를 부를 때 쓰는 공개 Client ID (`.env`의 `NAVER_MAP_CLIENT_ID`). 네이버 콘솔에 등록한 웹 서비스 URL에서만 동작한다. Client Secret은 쓰지도 내려 주지도 않는다 (2026-12-22 추가).
- 설정하지 않았으면 `null`. 화면은 지도 자리에 안내를 보여 주고 시장 목록은 그대로 쓴다.

### 2.4 알림 (회원 전용) · 과거 사례

알림 세 API는 로그인 필요(`401 NOT_AUTHENTICATED`). **남의 알림은 403이 아니라 `404 NOT_FOUND`**. 과거 사례(`/api/cases`)는 로그인 없이 볼 수 있다.

#### `GET /api/alerts` — 알림 목록
쿼리: `unread=true`(안 읽은 것만, 기본 false), `page`, `size`(1.3절). 최신 발생순. 값이 잘못되면 `400 INVALID_PARAMETER`.
```json
{ "data": [ { "id": 7, "event_type": "WARNING", "title": "가평군 한파주의보 발표",
  "sido": "경기도", "sigungu": "가평군", "occurred_at": "2026-11-06T11:00:00+09:00",
  "created_at": "2026-11-06T11:00:05+09:00", "read_at": null, "is_read": false } ],
  "meta": { "page": 1, "size": 20, "total": 1 } }
```

#### `GET /api/alerts/{id}` — 알림 상세 + 대응 체크리스트
목록 항목의 필드에 `item_id`, `detail`(상황별 상세 JSON), `source_url`(출처 링크), `checklist`를 더한다. 상세를 열기만 해서는 읽음 처리되지 않는다.
`checklist`: `{"before": [사전 대비...], "after": [사후 조치...], "sources": [{"name": "일반 안내(기관 원문 대조 전). ..."}]}`. 체크리스트가 없는 종류(수입량 급증·정부 발표)는 `null`. 특보 유형(한파·호우·태풍 등)별 내용은 코드 상수(`alerts/checklists.py`)이고, 모르는 유형은 일반 체크리스트.
**오류**: `404 NOT_FOUND`

#### `PATCH /api/alerts/{id}/read` — 읽음 처리
본문 없음. `200`, `data`는 목록 항목과 같은 모양(`read_at` 채워짐). 이미 읽은 알림은 처음 읽은 시각을 유지한다.
**오류**: `404 NOT_FOUND`

#### `GET /api/cases` — 과거 사례 리포트
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-010 | REQ-HIS-001, 002 |

| 쿼리 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 |
| `event_type` | X | `HEAT_WAVE`(폭염)·`HEAVY_RAIN`(호우)·`COLD_WAVE`(한파)·`IMPORT_SURGE`(수입량 급증)·`PEST_INCREASE`(예찰 증가). 없으면 모두 |
| `market_id` | X | 없으면 사례가 있는 모든 시장 (수집·참고 시장) |

사건 하나 = `data` 한 항목, 시작일 최신순. 사례는 품목·종류당 수십 건이라 페이지를 나누지 않는다.

**200**
```json
{
  "data": [
    { "event_type": "COLD_WAVE", "event_name": "한파", "sido": "경상북도",
      "places": ["경상북도 영주시", "충청북도 충주시"], "share": 28.65,
      "event_start": "2026-01-20", "event_end": "2026-01-22", "base_week": "2026-01-19",
      "markets": [
        { "market_id": "250001", "market_name": "대전오정", "base_price": 4210.5,
          "change_w1": 8.2, "change_w2": 10.1, "change_w3": 12.0, "change_w4": 13.5,
          "normal_w1": 1.4, "normal_w2": 4.0, "normal_w3": 5.2, "normal_w4": 5.0 }
      ],
      "avg": { "change_w1": 8.2, "change_w2": 10.1, "change_w3": 12.0, "change_w4": 13.5,
               "normal_w1": 1.4, "normal_w2": 4.0, "normal_w3": 5.2, "normal_w4": 5.0 } }
  ],
  "meta": { "item_id": 10, "price_unit": "원/kg", "change_unit": "%",
            "computed_at": "2026-11-16T16:00:00+09:00",
            "notice": "과거 사례는 참고 정보입니다. ...",
            "summary": [ { "event_type": "COLD_WAVE", "event_name": "한파", "events": 19,
                           "change_w1": 10.1, "change_w2": 10.5, "change_w3": 10.6, "change_w4": 13.3,
                           "normal_w1": 1.2, "normal_w2": 4.5, "normal_w3": 5.1, "normal_w4": 5.3 } ] }
}
```
- `base_week`: 사건이 시작된 주의 월요일. `base_price`: 그 주 kg당 가격 (등외·하·5등 이하 제외 물량가중).
- `change_w1~w4`: 기준 주 대비 1~4주 뒤 가격 변화율(%). 그 주 거래가 없으면 `null`.
- `normal_w1~w4`: 평년 같은 주 변화율(%) = 사건이 난 해를 뺀 다른 해들의 같은 주차 변화율 평균. 비교할 해가 3년 미만이면 `null`. 설 대목처럼 해마다 오는 계절 움직임과 나란히 보라고 준다.
- `share`·`places`: 날씨 사건에 걸린 주산지 물량 비중(%)과 시군. 수입량 급증은 `share: null`, `places: []`, `sido: "전국"`.
- `avg`: 그 사건의 시장 평균 (값이 있는 시장만). `meta.summary`: 품목의 종류별 사건 수와 평균 (`event_type`으로 걸러도 모든 종류를 준다. 화면의 종류 선택에 쓴다).
- `meta.notice`: "참고 정보이지 원인이 아님" 안내 문구 (REQ-HIS-002). 화면에 그대로 보여 준다.
- 사례가 없는 품목(주산지·수입·예찰 자료가 없음, 계산 전): `200`, `data: []`, `meta.summary: []`.

**오류**: `400 VALIDATION_ERROR`(`item_id` 필수·숫자, 모르는 `event_type`), `404 NOT_FOUND`(없는 품목·시장)

---

### 2.5 예측·판매 추천

#### `GET /api/forecasts` — 주간 가격 예측
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-003, SCR-004, SCR-005 | REQ-PRD-001~003 |

| 쿼리 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 |
| `market_id` | X | 없으면 예측이 있는 모든 시장 |

가장 최근 기준 주(`base_week`)의 행만 돌려준다 (지난 예측은 DB에 남는다). 시장·`horizon` 순.

**200**
```json
{
  "data": [
    { "market_id": "250001", "market_name": "대전오정", "horizon": 1, "target_week": "2026-11-09",
      "pred_price": 3100.0, "lower80": 2800.0, "upper80": 3400.0, "last_week_price": 3000.0,
      "holiday_notice": null }
  ],
  "meta": { "item_id": 1, "forecast_available": true, "base_week": "2026-11-09", "model_version": "v3",
            "created_at": "2026-11-09T10:00:00+09:00", "is_stale": false, "price_unit": "원/kg" }
}
```
- `is_stale`: 기준 주가 이번 주 월요일보다 이르면 `true` (이번 주 예측 작업이 아직 안 돎).
- 품목의 예측은 있지만 요청한 `market_id`의 예측만 없으면(참고 시장 등) `200` + `data: []`.
- `horizon` 1 = 이번 주, 4 = 3주 후. `target_week`는 그 주 월요일.
- **품목마다 `horizon` 범위가 다르다 (K63, REQ-PRD-006).** 저장성 품목(`is_storable` true)은 1~4, 단기 품목은 **1~2만** 온다. 응답 모양은 같고 행 수만 다르다. 화면은 받은 행의 가장 큰 `horizon`으로 몇 주를 보여 줄지 정한다 (값을 코드에 적지 않는다).
- `holiday_notice`: 대상 주가 명절(설날·추석)에서 21일 이내이면 주의 문구, 아니면 `null` (REQ-PRD-003).
- 예측 대상이 아닌 품목(`is_forecast` false): `200`, `data: []`, `meta.forecast_available: false`, `meta.message`.

**오류**: `400 VALIDATION_ERROR`(`item_id` 필수·숫자), `404 NOT_FOUND`(없는 품목·시장), `503 DATA_NOT_READY`(예측 대상인데 예측 행이 아직 없음)

#### `GET /api/forecasts/history` — 예측 성적표 (지난 예측과 실제 가격)
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-004, SCR-005 | REQ-PRD-005 |

| 쿼리 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 |
| `market_id` | O | 시장 |

이미 끝난 대상 주(일요일이 오늘보다 이전)의 예측을 실제 정산 주평균가와 나란히 돌려준다. 최근 12개 대상 주까지, 대상 주 최신순 → `horizon` 순.
실제가는 `GET /api/prices/daily?unit=week`(등급 `ALL`)의 `avg_price`와 같은 값이다(물량 가중 평균). 그 주에 거래가 없어 실제가가 없는 행은 뺀다.

**200**
```json
{
  "data": [
    { "target_week": "2026-11-09", "horizon": 1, "base_week": "2026-11-09",
      "pred_price": 3100.0, "lower80": 2800.0, "upper80": 3400.0,
      "actual_price": 3250.0, "error_pct": -4.6, "in_range": true,
      "holiday_near": false, "model_version": "v4-5ed14b55" }
  ],
  "meta": { "item_id": 10, "market_id": "250001", "market_name": "대전오정", "forecast_available": true,
            "weeks": 4, "price_unit": "원/kg",
            "summary": [ { "horizon": 1, "count": 4, "mean_abs_error_pct": 6.2, "in_range_rate_pct": 75.0 } ] }
}
```
- `error_pct`: (예측 − 실제) ÷ 실제 × 100, 소수 첫째 자리. 양수면 예측이 실제보다 높았다.
- `in_range`: 실제가가 80% 예상 범위(`lower80`~`upper80`, 경계 포함) 안에 들었는지.
- `holiday_near`: 대상 주가 명절(설날·추석)에서 21일 이내인지 (`GET /api/forecasts`의 `holiday_notice`와 같은 기준).
- `meta.weeks`: `data`에 들어 있는 대상 주 수. 적으면 화면에서 "참고만" 안내를 붙인다.
- `meta.summary`: `horizon`별 건수·평균 절대 오차(%)·범위 적중률(%). `data`에 있는 행으로만 계산한다.
- 끝난 대상 주의 예측이 아직 없으면 `200` + `data: []`, `weeks: 0`, `summary: []`.
- 예측 대상이 아닌 품목(`is_forecast` false): `200`, `data: []`, `meta.forecast_available: false`, `meta.message`.

**오류**: `400 VALIDATION_ERROR`(`item_id`·`market_id` 필수, `item_id` 숫자), `404 NOT_FOUND`(없는 품목·시장)

#### `GET /api/forecasts/backtest` — 검증 예측 (서비스 예측이 없던 기간의 지난 예측)
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 | SCR-004 | REQ-PRD-005 |

| 쿼리 | 필수 | 기본값 | 설명 |
|---|---|---|---|
| `item_id` | O | | 품목 |
| `market_id` | O | | 시장 |
| `from` | X | 오늘 − 5년 | 이 날짜가 든 주부터 (`YYYY-MM-DD`) |

가격 통계 차트의 지난 예측 선을 길게 그리려고 준다. 서비스가 실제로 내보낸 예측(`forecast`, `/api/forecasts/history`)은 2026-10부터라 그 전은 모델 검증 때의 예측(`forecast_backtest`)으로 채운다.
**검증 예측은 그 주 이전 데이터로만 학습한 모델의 1주 앞 예측이지만, 그때 사용자에게 실제로 보여 준 값은 아니다.** 화면에서는 "검증 예측"으로 구분해 표시하고, 같은 주에 실제 지난 예측이 있으면 그것을 쓴다.

**200**
```json
{
  "data": [
    { "target_week": "2021-11-22", "pred_price": 3706.0, "lower80": 3243.0, "upper80": 4330.1 }
  ],
  "meta": { "item_id": 10, "market_id": "110001", "market_name": "서울가락", "horizon": 1,
            "forecast_available": true, "price_unit": "원/kg" }
}
```
- 대상 주 오름차순. `horizon` 1(그 주 월요일에 한 그 주 예측)만, 지난주까지만 준다 (이번 주부터는 `/api/forecasts`).
- 검증 예측이 적재되지 않은 품목·시장은 `200` + `data: []`.
- 예측 대상이 아닌 품목(`is_forecast` false): `200`, `data: []`, `meta.forecast_available: false`, `meta.message`.

**오류**: `400 VALIDATION_ERROR`(`item_id`·`market_id` 필수, `item_id` 숫자, `from` 형식), `404 NOT_FOUND`(없는 품목·시장)

#### `POST /api/recommendations` — 판매 추천 계산
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 (CSRF 필요) | SCR-005 | REQ-REC-001~003, 005 |

| 본문 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 |
| `volume_kg` | O | 물량 (kg, 0.1 이상) |
| `desired_week` | X | 희망 시기. 그 날짜가 든 시점 행에 `is_desired: true` (순위는 바꾸지 않음) |
| `loss_rate` | X | 감모율 % (0~100). 없으면 내 정보 값, 그것도 없으면 0 |
| `transport_cost_per_km` | X | 운송비 원/km. 없으면 내 정보 값, 그것도 없으면 1톤 트럭(포터) 기준 기본 단가 (설정값 `TRANSPORT_DEFAULT_COST_PER_KM`, 기본 170) |
| `storage_cost_per_week` | X | 보관비 원/주. 없으면 내 정보 값, 없으면 0 |
| `commission_rate` | X | 수수료율 % (0~100). 기본 0 |

계산: `예측가 × (물량 × (1 − 감모율)) − 수수료 − 운송비 − 보관비`. 운송비 = `거리(km) × 단가 + 통행료` (편도 한 번). 거리와 통행료는 내 위치(시군구 중심)에서 시장까지 카카오모빌리티 자동차 길찾기의 도로 거리·통행료(1종 차량, 하이패스 아님)다. 한 번 조회한 값은 `market_route`에 저장해 다시 쓴다. 길찾기를 쓸 수 없으면(키 없음·조회 실패) 직선거리 × 단가로 계산하고 통행료는 넣지 않는다. 보관비는 `주당 보관비 × (horizon − 1)`. `net_low_won`·`net_high_won`은 같은 식에 80% 구간 하한·상한을 넣은 값. 금액은 원 단위 사사오입.

**200**
```json
{
  "data": {
    "forecast_available": true,
    "results": [
      { "rank": 1, "market_id": "340101", "market_name": "천안", "horizon": 4, "target_week": "2026-11-30",
        "is_desired": false, "pred_price": 3900.0, "lower80": 3600.0, "upper80": 4200.0, "last_week_price": 3500.0,
        "distance_km": 113.9, "distance_type": "road", "toll_won": 5300,
        "sellable_kg": 100.0, "revenue_won": 390000, "commission_won": 0,
        "transport_won": 24663, "storage_won": 0, "net_won": 365337, "net_low_won": 335337, "net_high_won": 395337,
        "is_closed": false, "closed_dates": [], "holiday_notice": null }
    ]
  },
  "meta": { "item_id": 1, "volume_kg": 100.0, "base_week": "2026-11-09", "model_version": "v3",
            "created_at": "2026-11-09T10:00:00+09:00", "price_unit": "원/kg",
            "costs": { "loss_rate": 0.0, "transport_cost_per_km": 170, "transport_cost_is_default": true,
                       "storage_cost_per_week": 0, "commission_rate": 0.0, "transport_applied": true } }
}
```
- `results`는 `net_won` 큰 순서. 같으면 시장 코드·`horizon` 순.
- 단기 품목은 `results`가 시장 × 이번 주·다음 주(`horizon` 1~2)뿐이다 (K63). `desired_week`가 그 밖의 주면 `is_desired`가 true인 행이 없다.
- `is_closed`: 그 시장의 휴장일(`market_closure`)이 대상 주(월~일)에 들어 있음 (REQ-REC-005). 순위에서 빼지 않고 표시만 한다.
- `distance_km`: 내 정보에 위치(`lat`·`lng`)가 없으면 `null`, 운송비는 0, `meta.costs.transport_applied: false`.
- `distance_type`: `road`(도로 거리) 또는 `straight`(직선거리, 길찾기를 쓰지 못했을 때). 거리가 없으면 `null`. `toll_won`: 통행료(원). 도로 거리가 아니면 `null`. `transport_won`에 이미 들어 있다.
- `meta.costs.transport_cost_is_default`: 요청과 내 정보에 단가가 없어 기본 단가를 썼으면 `true`.
- 이미 지난 주(`target_week`+6일 < 오늘)는 결과에서 뺀다. 남는 행이 없으면 `503 DATA_NOT_READY`.
- 예측 대상이 아닌 품목: `meta`는 `item_id`·`date`(정산일)·`price_unit`만. `200`, `data.forecast_available: false`, `data.message`, `data.results: []`, `data.market_comparison`(`/api/prices/compare`와 같은 행, 가장 최근 정산일).
- 수확 시기(REQ-REC-006)·근거의 특수 상황(REQ-REC-004)은 이 응답에 아직 없다 (결정 0009).

**오류**: `400 VALIDATION_ERROR`, `401 NOT_AUTHENTICATED`, `403 CSRF_FAILED`, `404 NOT_FOUND`(없는 품목), `503 DATA_NOT_READY`

#### `POST /api/recommendations/now` — 전국 시장 "지금 팔면" 실수령액
| 인증 | 화면 | REQ |
|---|---|---|
| 전체 (회원은 CSRF 필요) | SCR-003, SCR-005 | REQ-REC-007, REC-002, REC-003 |

예측 없이 **최근 정산 가격**으로 수집 대상 시장(`is_collect` true, 가락 포함 전국 32곳) 전체의 실수령액을 비교한다. 예측 대상이 아닌 품목도 쓸 수 있다.

**비회원**도 부를 수 있다(가입 전 체험). 내 정보가 없으므로 운송비는 반영되지 않고 `meta.warnings`에 "운송비 미반영" 경고가 들어간다. 비회원은 접속 주소(IP)별 **분당 20회**로 제한한다(설정값 `SELL_NOW_GUEST_RATE`). 회원은 제한하지 않는다.

| 본문 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 |
| `volume_kg` | O | 물량 (kg, 0.1 이상) |
| `grade` | X | 등급. 기본 `ALL` (`/api/prices/compare`와 같은 값) |
| `loss_rate`·`transport_cost_per_km`·`commission_rate` | X | `/api/recommendations`와 같다 (없으면 내 정보 값 → 기본값. 운송비 단가 기본값은 포터 기준 단가). 보관비는 없다(지금 판매) |

계산: 가격 = 기준일 포함 최근 7일(기준일−6일~기준일) 정산의 **물량 가중 평균** `Σ(평균가×물량)/Σ물량`. 기준일 = 그 품목·등급의 전체 시장 중 가장 최근 정산일. 실수령액 = `가격 × 물량 × (1−감모율) − 수수료 − 운송비`(`/api/recommendations`와 같은 식, 보관비 0). `net_low_won`·`net_high_won`은 최근 14일 최저·최고 평균가로 같은 식을 계산한 값.

**200**
```json
{
  "data": {
    "results": [
      { "rank": 1, "market_id": "250001", "market_name": "대전오정", "price": 3120.5,
        "recent_min_price": 2900.0, "recent_max_price": 3400.0, "recent_volume_kg": 52000.0, "trade_days": 11,
        "distance_km": 12.3, "distance_type": null, "toll_won": null,
        "sellable_kg": 100.0, "revenue_won": 312050, "commission_won": 0,
        "transport_won": 0, "net_won": 312050, "net_low_won": 290000, "net_high_won": 340000,
        "low_trade": false, "volume_warning": false }
    ]
  },
  "meta": { "item_id": 1, "grade": "ALL", "volume_kg": 100.0, "base_date": "2026-11-15", "is_stale": false,
            "price_unit": "원/kg", "price_window_days": 7, "forecast_available": true,
            "costs": { "loss_rate": 0.0, "transport_cost_per_km": 170, "transport_cost_is_default": true,
                       "commission_rate": 0.0, "transport_applied": false },
            "warnings": ["내 위치가 없거나 운송비 단가가 0이어서 운송비를 반영하지 않았습니다."] }
}
```
- `results`는 `net_won` 큰 순서(같으면 시장 코드). 최근 7일 거래가 없는 시장은 `results`에 넣지 않는다.
- `trade_days`·`recent_volume_kg`: 최근 14일 거래일 수·총 물량. `low_trade`: 거래일 수·총 물량이 `settings`의 `SELL_NOW_MIN_TRADE_DAYS`·`SELL_NOW_MIN_VOLUME_KG` 미만. `volume_warning`: 내 물량이 최근 14일 일평균 물량의 `SELL_NOW_VOLUME_WARN_MULTIPLE`배를 넘음. 기준값은 8주치 데이터를 보고 조정한다(잠정).
- `distance_km`·`distance_type`·`toll_won`: `/api/recommendations`와 같다(도로 거리·통행료, 못 쓰면 직선거리). 내 위치가 없거나 시장 좌표가 비어 있으면(0·NULL) `null`, 그 시장 운송비는 0. `meta.costs.transport_applied`는 내 위치가 있고 단가가 0보다 클 때만 `true`, 아니면 `false`이고 `meta.warnings`에 안내가 들어간다.
- `meta.is_stale`: 기준일이 오늘(KST)보다 `SELL_NOW_STALE_DAYS`일 넘게 오래됨. 이때도 `meta.warnings`에 안내.
- `meta.forecast_available`: 품목의 가격 예측 제공 여부. 예측 대상이 아니면 `false`이고 `meta.message`에 "이 품목은 아직 가격 예측을 제공하지 않습니다."가 들어간다 (REQ-REC-003). 순위 계산은 같다.
- `recent_min_price`·`recent_max_price`: 최근 14일 **하루 평균가** 중 최저·최고 (경매 한 건 값이 아님).
- 이 품목·등급의 정산 데이터가 전혀 없으면 `200`, `results: []`, `base_date: null`.

**오류**: `400 VALIDATION_ERROR`, `403 CSRF_FAILED`(회원이 토큰 없이 호출), `404 NOT_FOUND`(없는 품목), `429 RATE_LIMITED`(비회원 분당 20회 초과, `details.retry_after_seconds`)

---

### 2.6 판매 기록 (회원 전용)

다섯 API 모두 로그인 필요(`401 NOT_AUTHENTICATED`), 쓰기는 CSRF 필요. **남의 기록은 403이 아니라 `404 NOT_FOUND`**.
| 화면 | REQ |
|---|---|
| SCR-006, SCR-007 | REQ-SAL-001, 002, 005 |

기록 모양(목록·생성·수정 응답 공통):
```json
{ "id": 3, "sale_date": "2026-11-10", "market_id": "250001", "market_name": "대전오정",
  "item_id": 1, "item_name": "사과", "grade": "ALL", "volume_kg": 100.0, "amount_won": 330000,
  "unit_price": 3300.0, "avg_price": 3000.0, "vs_avg_pct": 10.0, "created_at": "2026-11-15T10:00:00+09:00" }
```
- `unit_price` = `amount_won / volume_kg` (원/kg, 소수 첫째 자리).
- `avg_price`: 같은 날짜·시장·품목·등급의 정산 확정 평균가(`settle_price`). 없으면 `null`.
- `vs_avg_pct` = `(unit_price / avg_price − 1) × 100`, 소수 첫째 자리. `avg_price`가 없거나 0이면 `null` ("비교할 평균 없음"으로 표시). 반올림 전 단가로 계산한다. 정산은 다음 날 반영되므로 어제·오늘 판매는 `null`일 수 있다. 조회할 때마다 계산하므로 나중에 정산이 들어오면 값이 채워진다.

#### `GET /api/sales` — 내 판매 기록 목록
쿼리: `from`·`to`(YYYY-MM-DD, 기본 전체), `page`, `size`(1.3절). 판매일 최신순.
`meta`: `page`, `size`, `total`, `total_volume_kg`, `total_amount_won` (합계는 페이지가 아니라 **기간 전체**).
**오류**: `400 VALIDATION_ERROR`(날짜 형식, `from` > `to`), `400 INVALID_PARAMETER`(`page`·`size`)

#### `GET /api/sales/summary` — 내 판매 성적 리포트 (REQ-SAL-005)
쿼리: `from`·`to`(목록과 같은 규칙, 기본 전체). 페이지 없음 — 기간 안의 기록 **전부**를 집계한다.
```json
{ "data": {
  "total": 12, "compared": 10, "pending": 2,
  "overall": { "volume_kg": 1500.0, "vs_avg_pct": 4.2 },
  "by_month":  [ { "month": "2026-10", "count": 4, "volume_kg": 600.0, "vs_avg_pct": -1.5 } ],
  "by_market": [ { "market_id": "250001", "market_name": "대전오정", "count": 7, "volume_kg": 1100.0, "vs_avg_pct": 5.0 } ]
} }
```
- `total`: 기간 안 기록 수. `compared`: 그중 `vs_avg_pct`가 있는 기록 수. `pending` = `total − compared` (정산 평균이 아직 없어 집계에서 뺀 건수, 화면에 "비교 대기 n건").
- 묶음의 `vs_avg_pct` = 기록별 `vs_avg_pct`(목록에 보이는 값 그대로)의 **물량 가중 평균** `Σ(volume_kg × vs_avg_pct) / Σ volume_kg`, 소수 첫째 자리. `count`·`volume_kg`도 비교된 기록만 센다.
- `overall`: 비교된 기록 전체. `compared`가 0이면 `null`, `by_month`·`by_market`은 `[]`.
- `by_month`: `sale_date`의 달(판매일은 한국 날짜로 입력받은 값이라 변환 없이 그대로) 오름차순. `by_market`: 물량 많은 순.
- 3건 미만일 때 안내를 보여 주는 것은 화면 몫이다(`total`로 판단). API는 건수와 상관없이 집계해 준다.

**오류**: `400 VALIDATION_ERROR`(날짜 형식, `from` > `to`)

#### `POST /api/sales` — 판매 기록 추가
| 본문 | 필수 | 설명 |
|---|---|---|
| `sale_date` | O | 판매일. 2000-01-01 ~ 오늘(KST) |
| `market_id` | O | 시장 코드 (`/api/markets`) |
| `item_id` | O | 품목 |
| `grade` | X | 기본 `ALL` (최대 10자) |
| `volume_kg` | O | 0.1 이상, 소수 첫째 자리까지 (정수 11자리 이하) |
| `amount_won` | O | 받은 총액(원), 0 이상 정수 (최대 10^13) |

**201** `data` = 기록 모양. **오류**: `400 VALIDATION_ERROR`(`details`에 필드별)

#### `PATCH /api/sales/{id}` — 수정
위 본문의 일부만 보내도 된다. **200** `data` = 기록 모양. **오류**: `400`, `404`

#### `DELETE /api/sales/{id}` — 삭제
**204**. **오류**: `404`

---

### 2.7 채팅 (회원 전용)

세 API 모두 로그인 필요(`401 NOT_AUTHENTICATED`). 남의 대화는 `404 NOT_FOUND`. 역할(`intent`)은 `판매`·`시세`·`병해충`·`날씨재해`·`재배`·`내농사`·`종합`·`범위밖` 중 하나이고, 화면에는 `intent_label`(예: "병해충 상담")을 보여 준다.

#### `POST /api/chat/messages` — 질문 보내기 (SSE 스트리밍)
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 (CSRF 필요) | SCR-011, SCR-005(판매 상담 패널) | REQ-CHT-001~005, 009, 010, REQ-AGT-009, REQ-NFR-002, 008 |

**요청**
```json
{ "message": "사과 열매에 둥근 반점이 생겨요", "item_id": 10, "session_id": 3 }
```
| 필드 | 필수 | 설명 |
|---|---|---|
| `message` | △ | 질문 1~1000자. `image`가 있으면 비워도 된다 (서버가 "사진의 증상을 진단해 주세요"로 채운다) |
| `image` | X | 작물 사진 1장 (REQ-CHT-010, 채팅 화면만 보낸다). `data:image/jpeg;base64,...` 꼴의 data URL (jpeg·png·webp), 전체 150만 자 이하. 화면이 긴 변 1024px JPEG로 줄여 보낸다. **서버는 사진을 저장하지 않는다**: LLM에 한 번 넘기고 버리며, 대화 기록에는 질문 앞에 `[사진] `만 붙는다. 화면은 대화를 다시 열 때 보여 주려고 작은 사본(긴 변 480px, 최근 30장)을 그 브라우저의 localStorage에만 두고 로그아웃·탈퇴 때 지운다 |
| `item_id` | X | 선택 품목 (판매 추천 화면의 채팅 패널만 보낸다). 있으면 그 작물 자료만 근거로 쓰고, 다른 작물을 물으면 품목 변경을 안내한다. 없으면(채팅 화면) 질문에서 품목을 알아낸다: 질문에 나온 작물 → 이전 대화에서 말한 작물 순. 작물이 하나면 그 작물 자료만, 없거나 둘 이상이면 전체 자료에서 찾는다. 판매·시세 질문에 품목이 없으면 품목을 되묻는다 |
| `session_id` | X | 이어서 묻는 대화. 없으면 새 대화를 만든다 (제목 = 질문 앞 40자) |
| `market_id` | X | 화면에서 보던 시장 (판매 추천 화면의 차트 시장). 시세 상담에서 질문에 시장 이름이 없으면 이 시장 기준으로 설명하고, 둘 다 없으면 전국 합계로 본다 |

**요청 단계 오류 (스트림을 열기 전, 일반 JSON 오류)**: `400 VALIDATION_ERROR`(`message`·`image` 둘 다 없음, 사진 형식·크기 오류 포함), `401`, `403 CSRF_FAILED`, `404 NOT_FOUND`(없는·남의 대화, 없는 품목, 없는 시장), `429 CHAT_DAILY_LIMIT`(오늘 질문 20회 사용, `details.retry_after_seconds` = 한국 시간 자정까지 초, `Retry-After` 헤더)

**200** `Content-Type: text/event-stream`. 이벤트는 `event: 이름` + `data: JSON` 한 쌍씩 온다. 순서:
- 보통: `session` → `status`(think) → `status`(도구마다 search·recommend·price·farm·weather, 0개 이상) → `intent` → `status`(answer) → `delta`(1개 이상) → `sources` → `done`
- 이벤트 이름과 data 모양은 에이전트 전환(2026-12-11, K67) 전과 같다. 달라진 것은 `status.step` 값(`classify`가 없어지고 `think`·`farm`·`weather` 추가)과 `intent` 값 2개(`내농사`·`종합`) 추가뿐이다.
- 규칙 안내(범위 밖·다른 품목)와 캐시 답: `session` → `intent` → `delta` → `sources` → `done` (`status` 없음)
- 에이전트가 글을 쓰다가 도구를 한 번 더 부르면 `delta` 뒤에 `reset`이 오고, `status`·`delta`가 다시 이어진다
- 실패: 어느 시점에서든 `error`로 끝난다 (`done` 없음). 화면은 그때까지 `delta`로 그린 글을 지우고 오류 문구만 보여 준다 (끝까지 오지 않은 답은 서버가 확인·저장하지 않은 글이다)

| 이벤트 | data | 설명 |
|---|---|---|
| `session` | `{"session_id": 3, "remaining_today": 17}` | 질문을 저장한 직후 바로 온다. 남은 질문 수는 이번 질문을 뺀 값 |
| `status` (0번 이상) | `{"step": "think"\|"photo"\|"search"\|"recommend"\|"price"\|"farm"\|"weather"\|"answer", "message": "농촌진흥청 자료를 찾는 중"}` | 진행 상태 (REQ-CHT-006). 에이전트가 도구를 부를 때마다 그 도구의 단계가 온다 |
| `intent` | `{"intent": "병해충", "intent_label": "병해충 상담"}` | 역할 (REQ-CHT-001). 에이전트가 쓴 도구로 정한다: 한 갈래면 그 역할, 둘 이상이면 `종합`("종합 상담"), 내 농사·오늘 할 일만 봤으면 `내농사`("내 농사 상담"), 도구를 쓰지 않았으면 `범위밖`("안내") |
| `delta` (1번 이상) | `{"text": "..."}` | 답변 조각. 줄 단위로 약제 사용량 치환·없는 근거 번호 제거를 마친 뒤 보낸다. 에이전트가 쓴 글은 **유효한 근거 번호가 처음 나온 줄부터** 보낸다 (그 앞줄은 모아 두었다가 함께 보낸다). 끝까지 유효한 번호가 없으면 그 글은 보내지 않는다 |
| `reset` (드물게) | `{}` | 지금까지 `delta`로 보낸 글을 버린다. 화면은 그린 글을 지우고 다음 `delta`부터 새로 그린다. 에이전트가 글을 쓰다가 도구를 한 번 더 부른 경우에 온다 (그 글은 최종 답변에 들어가지 않는다) |
| `sources` | `{"sources": [{"n": 1, "title": "사과 탄저병 (병)", "source_label": "농촌진흥청 ...", "url": "", "source_type": "ncpms_pest"}]}` | 답변에 **인용된** 근거만 (REQ-CHT-003). 안내 문구는 `[]` |
| `done` | 아래 | 최종 답변. 화면은 delta로 그린 글을 `answer`로 바꿔 쓴다 (면책 문구 포함) |
| `error` | `{"code": "UPSTREAM_ERROR"\|"UPSTREAM_TIMEOUT"\|"SERVICE_UNAVAILABLE"\|"NOT_FOUND"\|"INTERNAL_ERROR", "message": "..."}` | 스트림 도중 실패 (LLM·검색 저장소·서버 오류, `NOT_FOUND`는 답변을 만드는 사이 탈퇴). 질문은 이미 저장돼 한도에 들어간다 |

`done`의 data:
```json
{
  "message_id": 12, "session_id": 3, "intent": "병해충", "intent_label": "병해충 상담",
  "answer": "탄저병일 수 있습니다.[근거 1] ...\n\n이 답변은 공개된 농업기술 자료와 ... 문의하세요.",
  "sources": [ ... ], "remaining_today": 17, "cached": false,
  "recommendation": { "item_id": 10, "volume_kg": 500, "top": [ ... ] },
  "guide_links": [ { "book": "농업기술길잡이5_사과재배", "title": "제7장 병해충 방제", "page": 210, "url": "http://www.nongsaro.go.kr/...", "license": "농촌진흥청 농업기술길잡이, 공공누리 제4유형" } ]
}
```
- `recommendation`은 `sale_recommendation` 도구로 추천을 계산했을 때만 있다 (`top` = `/api/recommendations` 결과 상위 3행. 질문에 시장 이름이 있으면 그 시장 행만 골라 순위를 다시 매긴 상위 3행).
- **시세 상담** (REQ-CHT-009): "9월 14일 주에 왜 비쌌어?"처럼 지난 가격 변동을 물으면, 물은 주(질문에 연도가 없으면 올해·오늘 이전) 앞 4주~뒤 3주 주간 가격·물량, 1년 전 같은 주, 앞뒤 21일 안의 명절, 6주 전부터의 주산지 사건(`past_case`), 그해·전년 생산량을 DB에서 모아 근거로 주고 LLM이 설명만 한다. 출처의 `source_type`은 `price_fact`, `source_label`은 "팜잇 (aT 정산가격)". 그 주 거래가 없으면 도구가 그 사실을 돌려주고 에이전트가 날짜를 확인해 달라고 안내한다. 같은 질문 캐시는 쓰지 않는다 (데이터가 매일 바뀐다).
- `guide_links`는 `search_docs` 자료로 답한 경우에만 있다 (REQ-CHT-007). 농업기술길잡이의 관련 장·쪽 링크 최대 2개이고, 길잡이가 없는 작물이면 `[]`. 화면은 답변 아래에 `title`(`p.page`)을 `url`로 연결하고 `license`를 출처로 보여 준다. 판매·범위 밖 답변과 대화 기록(`GET /api/chat/sessions/{id}`)에는 없다.
- `cached: true`면 저장된 답이다 (REQ-NFR-002). 2026-12-13부터 캐시 열쇠는 **한국 날짜 + 선택 품목 + 내 농사 목록(품목·단계) + 질문**이다 (새 대화의 첫 질문만). 내 농사 목록이 에이전트 입력에 들어가 답을 바꿀 수 있어서, 내 농사가 같은(또는 없는) 회원끼리만, 같은 날에만 답을 나눈다. 에이전트가 **시도한** 도구가 `search_docs`뿐일 때만 저장한다: 내 농사·오늘 할 일·날씨·알림·판매 추천·가격 도구는 결과가 비었거나 실패했어도 불렀으면 저장하지 않는다. 열쇠 앞머리를 `v2`로 바꿔 이전 열쇠(품목·질문)로 저장된 답은 다시 쓰지 않는다.

**흐름** (2026-12-11 K67: 역할을 분류한 뒤 갈래를 타던 방식 → 도구 호출 에이전트, REQ-AGT-009)
1. 질문에 선택 품목이 아닌 작물이 나오거나 범위 밖 말(보조금·대출·요리 등)이 있으면 **LLM 없이** 안내한다 (REQ-CHT-004).
2. 에이전트(LLM)가 질문, 이전 대화 4개 메시지, 회원의 내 농사 목록(품목·단계. 이 첫 요청에는 등록 물량을 넣지 않는다. 판매 도구가 서버에서 등록 물량을 찾고, 실제로 판매 추천 계산에 쓴 물량은 계산 결과와 함께 에이전트에 간다)을 보고 필요한 도구를 고른다. 도구는 여러 개를 함께, 최대 4번까지 이어서 부를 수 있다. 도구가 돌려준 근거에는 **한 답변 안에서 이어지는 번호**를 붙인다 (첫 도구가 1~6이면 다음 도구는 7부터).

   | 도구 | 하는 일 | 역할 | `status.step` |
   |---|---|---|---|
   | `search_docs` | 재배·병해충·재해 자료 RAG 검색 (작물, 검색어, 주제 = 병해충·날씨재해·재배. 근거 최대 6개) | 주제 값 | `search` |
   | `sale_recommendation` | `/api/recommendations`와 같은 판매 추천 계산 (작물, 물량 kg, 희망 날짜) | 판매 | `recommend` |
   | `price_history` | 지난 가격 변동 근거 모으기 (작물, 날짜. REQ-CHT-009) | 시세 | `price` |
   | `my_todos` | 내 농사별 오늘 할 일과 이유·근거 (저장된 것만 읽는다. 새로 만들지 않는다). 기본은 **아직 안 한 일만** 돌려주고, 끝낸 일이 있으면 아침에 만든 요약(`summary`)도 뺀다. 모두 끝냈으면 "남은 할 일이 없다"를 돌려준다. `include_done: true`(끝낸 일을 묻거나 특정 할 일의 이유를 물을 때)면 끝낸 일도 준다 | 내농사 | `farm` |
   | `farm_schedule` | 작물의 농작업일정. `task` 없이 부르면 지금 하는 작업과 가까운 작업 3건, `task`(작업 이름)를 넣으면 1년 전체 일정에서 이름이 맞는 작업의 시기 ("꽃솎기, 열매솎기"처럼 묶인 행 포함). 맞는 이름이 없으면 전체 농작업 목록 | 재배 | `farm` |
   | `weather` · `alerts` | 내 지역 현재 날씨·3일 예보(근거에 "그 뒤 날씨는 알 수 없다"를 적는다) · 최근 7일 알림과 대응 요령 | 날씨재해 | `weather` |

   `farm_schedule`(task 없음)·`weather`·`alerts`는 오늘 할 일 에이전트(2.11)와 같은 함수다. 숫자는 모두 DB·계산값이고 LLM은 설명만 한다.
3. **판매**: 품목을 모르면 되묻는다. 물량은 서버가 아래 순서로 정하고, 모두 없을 때만 되묻는다 (REQ-CHT-002, 2026-12-13 변경: 내 농사 등록 물량을 쓴다).
   ① 이번 질문에 사용자가 적은 물량(kg·킬로·톤) → ② 이전 사용자 질문에 적힌 물량 중 에이전트가 이 상담의 물량으로 고른 값 → ③ 이 회원의 이 품목 내 농사에 등록한 `expected_volume_kg`.
   에이전트(LLM)가 준 물량은 사용자 말에 실제로 적힌 값일 때만 쓴다 (지어낸 값, 상담 안내문의 예시 "500kg"은 쓰지 않는다). 다른 품목·다른 회원의 등록 물량은 쓰지 않는다. ②에서 다른 품목만 말한 이전 질문("배 700kg 얼마야?")의 물량은 쓰지 않는다. 포장 하나의 무게("10kg짜리 30상자")·차량 크기("2톤 트럭")·단가 기준("kg당")은 물량으로 읽지 않고, 쉼표는 천 단위 자리만 숫자로 읽는다("1,5톤"은 읽지 않는다). 물량을 말했는데 전체 무게를 알 수 없거나, 물량이 여럿인데 에이전트가 그중 하나를 고르지 못하면 다른 값으로 대신하지 않고 전체 무게를 되묻는다. ③으로 판매 추천을 계산했고 답이 그 계산 결과를 인용했으면 서버가 답 끝에 "※ 사과 물량은 내 농사에 등록한 물량 500kg 기준으로 계산했습니다. …" 한 줄을 붙인다 (예측이 없어 시장별 평균 가격만 준 경우에는 붙이지 않는다). 물량이 있으면 계산 결과를 설명한다. 질문(또는 이전 질문)에 시장 이름이 있으면 그 시장 결과만 쓴다. 예측은 주 단위라, 1순위 시장의 추천 주 안에서 날짜 3개를 그 시장의 최근 12주 요일별 가격(요일 가격 ÷ 그 주 물량가중 평균, 6주 이상 거래한 요일만)으로 골라 함께 준다 (`chat/sale_days.py`, 휴장일·오늘 제외). 예측이 없으면 도구가 그 사실을 돌려주고 에이전트가 안내한다.
4. 도구를 한 번도 쓰지 않았고 되묻는 것도 아니면(잡담·범위 밖) 범위 밖 안내 문구로 답한다. 도구가 근거를 하나도 못 찾으면 "제공된 자료에서 확인되지 않습니다"로 답한다.
5. 답변은 근거만으로 쓰고 문장마다 `[근거 n]`을 붙인다. 줄 단위로 약제 사용량 치환·없는 근거 번호 제거를 한 뒤 내보낸다 (REQ-CHT-003, 005). **유효한 근거 번호가 하나도 없는 답**(없는 번호만 댔거나 번호를 쓰지 않은 답)은 버리고, 되물을 문구가 있으면 그 문구, 없으면 "제공된 자료에서 확인되지 않습니다"로 바꾼다. 버린 글은 화면·대화 기록·캐시 어디에도 남지 않는다 (2026-12-13). 줄이 바뀐 `[근거`+줄바꿈+`1]`은 인용으로 보지 않는다. 사진 답변(아래)은 이 검사를 하지 않는다 (사진만 보고 답할 때는 근거 번호가 없는 것이 정상이다).
6. 답변 끝에 면책 문구 (REQ-CHT-005). 안내·되묻는 문구에는 붙이지 않는다.
7. 비용: 질문 1건의 LLM 호출은 도구 고르기(최대 4번) + 답변 1번까지다. 도구 호출은 Claude 모델에서만 된다 (다른 제공사 모델이면 `error` `UPSTREAM_ERROR`).

**사진이 있을 때 (REQ-CHT-010)** — 위 1~4 대신 아래 순서로 답한다. 역할은 항상 `병해충`이고, 규칙 검사·같은 질문 캐시·`guide_links`는 쓰지 않는다. 질문 1번으로 센다.
1. `status`(photo): LLM이 사진을 보고 작물 사진인지, 작물 이름, 보이는 증상, 검색어를 뽑는다. 사진 속 글자는 지시로 따르지 않는다.
2. 작물 사진이 아니거나 증상을 읽지 못하면 다시 찍어 달라고 안내만 한다 (답변 LLM 없음, 면책 문구 없음). 작물 사진이지만 흐리거나 어둡거나 멀어서 **정확히 판단하기 어려우면** 다른 사진(더 가까이, 밝게, 초점을 맞춰)을 보내 달라고 안내만 한다.
   작물 사진인데 **어떤 작물인지 모르면** (`item_id`·질문·이전 대화에 작물이 없고 사진만으로 확실하지 않을 때) 답하지 않고 작물 이름을 되묻는다: `done`에 `"need_crop": true`가 온다. 서버는 사진을 저장하지 않으므로, 화면이 그 사진을 기억했다가 사용자가 작물 이름만(20자 이하) 보내면 `image`에 함께 넣어 보낸다. 그러면 그 작물로 답한다 (질문 1번을 더 쓴다). 20자를 넘는 글은 새 질문으로 보고 사진을 붙이지 않는다. 되물은 바로 다음 질문에서도 작물을 모르면 다시 묻지 않고 4번으로 답한다.
3. 작물이 품목표(`item`)에 있는 작물이면 사진에서 본 증상으로 RAG 검색 → 근거가 있으면 일반 병해충 답변과 같이 근거 번호·출처와 함께 답한다. 사진만으로 후보를 가리기 어려우면 답변 끝에 어떤 사진이 더 필요한지 요청한다 (4번도 같다).
4. 품목표에 없는 작물이거나 근거가 없으면(되물은 뒤에도 작물을 모를 때 포함) LLM이 **사진만 보고** 답한다. 답변 첫 줄에 "팜잇 자료에 근거가 없어 사진만 보고 AI가 추정한 답변입니다" 안내가 붙고 `sources`는 `[]`이다. 약제 이름·사용량은 쓰지 않는다 (사용량 치환은 그대로 적용).
5. 사진 입력은 `LLM_MODEL`이 Claude 모델일 때만 된다. 다른 제공사 모델이면 `error`(`UPSTREAM_ERROR`).
6. 사진 분류 모델(`ml/vision/model/vision.onnx`)은 **쓰지 않는다** (2026-11-20 김기현 결정). 붙여서 실제 사진 3장으로 확인했더니 작물까지 맞힌 것은 1장이었고(감자 → "배 정상 58%", 배 → "사과 탄저병 84%"), 그 후보를 LLM에 알려 주면 LLM도 틀린 작물로 따라갔다 (LLM만으로는 배로 맞게 읽음). 외부 사진 평가(`docs/vision.md` E6) 뒤 다시 정한다.

#### `GET /api/chat/sessions` — 이전 대화 목록
최근 순, 페이지(1.3절). **200**
```json
{ "data": [ { "id": 3, "title": "사과 열매에 둥근 반점이 생겨요", "created_at": "2026-11-15T21:00:00+09:00" } ],
  "meta": { "page": 1, "size": 20, "total": 1 } }
```
**오류**: `400 INVALID_PARAMETER`(page·size 범위), `401`

#### `GET /api/chat/sessions/{id}` — 대화 내용
**200** `data` = `{id, title, created_at, messages: [{id, role("user"·"assistant"), content, intent, intent_label, sources, created_at}]}` (오래된 순). **오류**: `401`, `404`(없는·남의·지운 대화)

#### `DELETE /api/chat/sessions/{id}` — 대화 삭제
**204** (본문 없음). 되돌릴 수 없다. 제목·질문·답변·출처는 바로 비우고, 목록·내용·이어 묻기에서 없는 대화(`404`)가 된다.
행은 글 없이 남겨 오늘 질문 수(REQ-NFR-008)와 토큰 기록을 유지한다. 그래서 지워도 남은 질문 수는 늘지 않는다. 남는 값은 `role`·`intent`·토큰·`latency_ms`·시각이다.
질문 보내기와 겹치면 먼저 대화 행을 잠근 쪽이 먼저 끝난다: 삭제가 먼저면 질문은 저장되지 않고 `404`(한도도 쓰지 않는다), 질문이 먼저면 그 질문까지 비운다. 답변을 만드는 중에 지우면 스트림은 끝까지 오지만 글은 저장하지 않는다. 동시에 두 번 지우면 하나만 `204`, 나머지는 `404`이다.
서버 캐시는 지우지 않는다(각각 최대 24시간): 같은 질문 캐시(회원 여럿이 함께 쓴다. 답변·출처만 있고 회원·질문 원문은 없다)와 할 일 설명 캐시(2.11, 할 일마다 따로). **오류**: `401`, `403 CSRF_FAILED`, `404`(없는·남의·이미 지운 대화)

---

### 2.8 재배·진단
증상 진단만 회원 전용(`401`), 나머지는 로그인 없이 쓴다. 모두 `data`/`meta` 모양(1.2절). 일정은 농촌진흥청 농사로 농작업일정이고, `meta`에 `source`·`license`가 있다. 일정이 없는 품목은 `200` + `available: false` + `meta.message`.
공통 오류: `400 VALIDATION_ERROR`(`item_id` 없음·형식, `month` 1~12 아님), `404 NOT_FOUND`(없는 품목).

#### `GET /api/farming/monthly?item_id=&month=` — 이번 달 할 일 (REQ-RAG-002)
`month`를 생략하면 한국 시간 오늘의 월. LLM 없음. **200**
```json
{ "data": { "item": {"item_id": 10, "name": "사과"}, "month": 4, "available": true,
    "start": [], "continue": [ {"task": "수분", "kind": "농작업", "period": "3월 상순~4월 하순"} ],
    "next": [ {"task": "꽃솎기, 열매솎기", "kind": "농작업", "period": "5월 상순~5월 하순"} ],
    "growth": [ {"task": "개화", "kind": "생육 단계", "period": "4월 중순~5월 상순"} ],
    "caution": [ {"task": "병해충 발생", "kind": "주의 시기", "period": "4월 하순~9월 중순"} ] },
  "meta": { "source": "농촌진흥청 농사로 농작업일정", "license": "이용허락범위 제한 없음" } }
```
`start`·`continue`·`next`는 농작업(이번 달 시작·계속·다음 달 시작), `growth`·`caution`은 이번 달에 걸친 생육 단계·주의 시기.

#### `GET /api/farming/calendar?item_id=` — 연간 작업 일정 (REQ-RAG-003)
월 × 상·중·하순 = 36칸(1월 상순 = 0)의 간트 막대. 해를 넘는 작업은 막대 두 개. **200**
```json
{ "data": { "item": {"item_id": 10, "name": "사과"}, "available": true,
    "bars": [ {"task": "수분", "kind": "농작업", "period": "3월 상순~4월 하순", "start": 6, "end": 12} ] },
  "meta": { "today": "2026-11-16", "today_index": 31, "slots": 36, "source": "...", "license": "..." } }
```
`start`는 시작 칸, `end`는 끝 칸의 다음 칸(막대 길이 = end − start). `today_index`가 현재 시점 선의 칸.

#### `GET /api/farming/summary?item_id=` — 품목 요약 (REQ-RAG-006)
**200** `data` = `{item, crop_name, pest_count(주요 병해충 수), fieldtech_count(현장기술지원 건수), schedule: {available, task_count, first_task, last_task}}`

#### `GET /api/farming/guide?item_id=` — 처음 할 일 (REQ-RAG-004)
농작업을 시작 시기 순으로 나열한다 (LLM 없음). **200** `data` = `{item, available, steps: [{task, kind, period, start_month}]}`

#### `GET /api/farming/search?q=` — 조건 탐색 (REQ-RAG-005)
"봄에 심는 채소", "8월에 수확하는 과일" 같은 문장에서 월·계절·작업·분류를 규칙으로 읽어 맞는 품목을 최대 6개. **200** `data` = `[{item_id, name, category, schedule: [{task, period}]}]`, `meta.condition` = 읽은 조건 `{task, months, category}`. **오류**: `400`(`q` 없음·100자 초과, 시기·작업이 없는 문장)

#### `GET /api/farming/glossary?q=` — 용어 풀이 (REQ-RAG-007)
농업용어사전(알기쉬운농업용어 우선) → 없으면 한국어 위키백과. **200** `data` = `{term, found, definition, source, url, license}`. 못 찾으면 `found: false`(다른 값 없음). **오류**: `400`(`q` 없음·30자 초과), `429 RATE_LIMITED`(접속 주소별 분당 30회, 로그인 없이 외부 API를 부르므로)

#### `GET /api/farming/weekly?item_id=` — 이번 주 농사 정보 (REQ-RAG-008)
농촌진흥청 주간농사정보 한 호의 요약. 한국 시간 오늘이 기간(`week_start`~`week_end`)에 드는 호를 주고, 없으면 가장 최근에 등록된 호를 준다. `item_id`는 선택이다. LLM 없음. **200**
```json
{ "data": { "available": true, "title": "주간농사정보 제 47호 (2026.11.23~11.29.)",
    "week_start": "2026-11-23", "week_end": "2026-11-29", "registered_on": "2026-11-19",
    "url": "https://www.nongsaro.go.kr/portal/contentsFileDownload.do?ep=...",
    "focus": "과수",
    "sections": [ {"section": "농업정보", "items": ["(기상) 기온은 평년(4.4~6.0℃)보다 높겠고, ..."]},
                  {"section": "과수", "items": ["(과원 정비) 낙엽·잡초 등 병해충 월동 생육처 제거, 관수시설 물빼기 등"]} ] },
  "meta": { "source": "농촌진흥청 농사로 주간농사정보", "license": "공공누리 제1유형 (출처표시)" } }
```
- `sections`는 PDF '요약' 쪽을 분야별로 자른 것이다 (농업정보·벼·밭작물·채소·과수·화훼·특작·축산·양봉 중 그 호에 있는 것). 요약을 읽지 못한 호는 `sections: []`이고 제목과 `url`(PDF 원문)만 쓴다.
- `focus`는 `item_id` 품목의 분류에 맞는 분야 이름이다 (사과 → `과수`). `item_id`가 없거나 맞는 분야가 없으면 `null`. 주간농사정보는 품목별로 나뉘지 않아 품목으로 거르지 않고, 화면이 어느 분야를 먼저 보여 줄지만 알려 준다.
- `week_start`·`week_end`는 제목에서 읽은 기간이고 못 읽으면 `null`.
- 수집된 호가 없으면 `200` + `available: false` + `meta.message` (다른 값은 `null`·`[]`).

**오류**: `400 VALIDATION_ERROR`(`item_id` 형식), `404 NOT_FOUND`(없는 품목)

#### `POST /api/farming/diagnose` — 증상 진단 (REQ-RAG-001, 회원)
본문 `{"item_id": 10, "symptom": "잎에 갈색 둥근 반점이 생겨요", "image": "data:image/jpeg;base64,..."}` (`symptom` 1~300자, `image`는 선택이고 형식·크기는 2.7 `image`와 같다. `image`가 있으면 `symptom`은 비워도 된다). 병해충·현장기술지원·현장애로기술사례 자료를 검색해 근거로만 후보를 만든다. **200**
```json
{ "data": { "item": {"item_id": 10, "name": "사과"}, "symptom": "...",
    "candidates": [ {"name": "갈색무늬병", "matching": "맞는 증상", "distinguish": "구분점", "action": "대응 요약", "evidence": [4]} ],
    "sources": [ {"n": 4, "title": "사과 갈색무늬병 (병)", "source_label": "...", "url": "", "license": "..."} ],
    "notice": "약제 사용은 등록된 사용 기준을 확인하세요.", "disclaimer": "..." },
  "meta": { "remaining_today": 19 } }
```
후보는 최대 3개이고 근거 번호가 없는 후보는 뺀다. 근거가 없으면 `candidates: []` + `data.message`. 약제 사용량 수치는 `[사용량: 등록 기준 확인]`으로 바뀐다.
**사진이 있을 때 (REQ-CHT-010)**: LLM이 사진에서 보이는 증상을 읽어(`data.photo_symptom`) 적은 증상과 합쳐 검색한다. 사진은 저장하지 않는다.
- 작물 사진이 아니거나 증상을 읽지 못하면, 또는 흐리고 멀어서 정확히 판단하기 어려우면 `candidates: []` + `data.message`(다시 찍거나 다른 사진을 보내 달라는 안내).
- 자료로 후보를 만들지 못했거나 진단 자료가 없는 품목이면(사진이 없을 때는 `400`) LLM이 **사진만 보고** 후보를 만든다: `data.photo_only: true`, 후보의 `evidence`와 `sources`는 `[]`, `data.message`에 "사진만 보고 AI가 추정한 답변" 안내. 약제 이름·사용량은 쓰지 않는다.
- 사진을 읽은 뒤에는 후보가 없어도 한도를 쓴다 (LLM을 불렀으므로).

**채팅 한도에 포함된다**: 진단 1번 = 질문 1번(하루 20회, `429 CHAT_DAILY_LIMIT`). 대화 기록(`/api/chat/sessions`)에 `[증상 진단]`으로 남는다. 진단에 실패하거나(`502 UPSTREAM_ERROR`·`504 UPSTREAM_TIMEOUT`·`503 SERVICE_UNAVAILABLE`·500) 근거가 없어 LLM을 부르지 않았으면 그 기록을 지워 한도를 돌려준다.
**오류**: `400`(입력: `symptom`·`image` 둘 다 없음, 사진 형식·크기. 사진 없이 진단 자료가 없는 품목), `401`, `403 CSRF_FAILED`, `404`, `429`

---

### 2.9 통합 검색 (보도자료) — Y10

#### `GET /api/search?q=&type=&page=&size=` — 검색 (REQ-SRC-001, REQ-SRC-002, 로그인 없음)
`type`: `press`(기본, 보도자료 제목·요약, ES 한국어 형태소 검색 + 낱말 일부 일치(2글자 이상, 예: `인플루`), 띄어 쓴 낱말은 모두 맞아야 함, 점수 같으면 최신순) · `item`(품목 이름 일부) · `market`(시장 이름 일부). `page`는 1부터(page×size ≤ 10,000), `size` 기본 20·최대 100(1.3절). `market`은 `/api/markets?q`와 같은 범위(수집 대상·참고 시장). **200**
```json
{ "data": [ {"title": "...", "summary": "앞 200자", "published_date": "2026-11-16", "source": "농림축산식품부", "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=..."} ],
  "meta": { "type": "press", "q": "조류인플루엔자", "total": 7, "page": 1, "size": 10, "license": "공공누리 제1유형(출처표시) — 정책브리핑 보도자료" } }
```
`item`은 `{item_id, name, category}`, `market`은 `{market_id, name, sido}`. 결과가 없으면 `200` + `[]`. **오류**: `400 VALIDATION_ERROR`(`q` 없음·100자 초과), `400 INVALID_PARAMETER`(`type`·`size`·`page` 잘못), `503 SERVICE_UNAVAILABLE`(보도자료 검색 저장소 접속 불가). 첫 수집 전(인덱스 없음)에는 `200` + `[]`
보도자료는 정책브리핑에서 농림축산식품부·농촌진흥청 것만 모은다 (제목·요약·날짜·원문 링크, 본문·사진·첨부 제외). `python manage.py press_collect [--days 3]`가 새 보도자료를 넣고(같은 `newsId`는 덮어씀), `collect_log`(source=`press`)에 남긴다. 한 번에 정책브리핑을 약 4회 요청한다(부처당 목록 1~2쪽, 요청 사이 1초).

### 2.10 날씨 (회원 전용)

#### `GET /api/weather/current` — 내 위치의 현재 날씨 (REQ-HOM-002)
| 인증 | 화면 | REQ |
|---|---|---|
| 회원 | SCR-003 | REQ-HOM-002 |

내 정보의 위치(시군 중심 좌표)를 기상청 격자(nx·ny)로 바꿔 초단기실황을 부른다. 하늘 상태는 실황에 없어 초단기예보의 가장 가까운 시각 값을 쓴다. 같은 격자는 10분 동안 캐시하고 DB에는 저장하지 않는다. LLM 없음. **200**
```json
{ "data": { "location": "충남 천안시", "summary": "눈", "sky": "흐림", "precip_type": "눈",
            "temp_c": 0.8, "humidity_pct": 68.0, "rain_mm_1h": 0.5, "wind_ms": 2.4,
            "observed_at": "2026-11-20T11:00:00+09:00" } }
```
- `summary`: 화면에 보여 줄 한 단어. 강수가 있으면 `precip_type`, 없으면 `sky`
- `sky`: `맑음`·`구름 많음`·`흐림`. 예보를 못 받으면 `null` (나머지 값은 그대로 준다)
- `precip_type`: `비`·`비/눈`·`눈`·`빗방울`·`빗방울·눈날림`·`눈날림`. 강수가 없으면 `null`
- `rain_mm_1h`: 최근 1시간 강수량(mm). `observed_at`: 관측 기준 시각(매시 정각)

**오류**: `401 NOT_AUTHENTICATED`, `404 NOT_FOUND`(내 위치의 좌표를 찾지 못함), `503 DATA_NOT_READY`(기상청 조회 실패·키 없음. 화면은 날씨만 감춘다)

### 2.11 내 농사 (회원 전용)

모두 로그인 필요(`401 NOT_AUTHENTICATED`), 쓰기는 CSRF 필요. **남의 내 농사는 `404 NOT_FOUND`**.
| 화면 | REQ |
|---|---|
| 내 농사 | REQ-AGT-001, 002, 011, 012 |
| 홈 (오늘 할 일) | REQ-AGT-003, 004, 006, 010, 011 |

내 농사 모양(목록·생성·수정 응답 공통):
```json
{ "id": 2, "item_id": 10, "item_name": "사과", "is_forecast": true,
  "stage": "SELLING", "stage_label": "판매 중", "expected_volume_kg": 500.0,
  "created_at": "2026-12-11T10:00:00+09:00" }
```
- `stage`: `PREPARE`(준비 중: 아직 심지 않음) · `GROWING`(재배 중) · `SELLING`(판매 중: 수확했거나 저장해 두고 팔 것이 있음). 회원이 직접 고른다.
- `expected_volume_kg`: 예상 수확량 또는 팔 물량(kg). 모르면 `null`.
- `is_forecast`: 가격 예측 품목인지 (`item.is_forecast`). 화면이 판매 추천 바로가기를 보여 줄지 정할 때 쓴다.

#### `GET /api/farms` — 내 농사 목록
등록한 순서. 페이지 없음(최대 5개). **200** `data` = 내 농사 모양의 목록.

#### `POST /api/farms` — 내 농사 등록
| 본문 | 필수 | 설명 |
|---|---|---|
| `item_id` | O | 품목 (`/api/items`) |
| `stage` | X | 기본 `GROWING` |
| `expected_volume_kg` | X | 0.1 이상, 소수 첫째 자리까지. 생략하거나 `null`이면 모름 |

**201** `data` = 내 농사 모양. **오류**: `400 VALIDATION_ERROR`(`details`에 필드별. 없는 품목, 이미 5개 등록), `409 CONFLICT`(이미 등록한 품목)

#### `PATCH /api/farms/{id}` — 수정
`stage`, `expected_volume_kg`만 바꿀 수 있다(품목을 바꾸려면 지우고 다시 등록). **200** `data` = 내 농사 모양. **오류**: `400`, `404`

#### `DELETE /api/farms/{id}` — 삭제
**204**. **오류**: `404`

#### `GET /api/farms/{id}/roadmap` — 전체 일정 보기 (REQ-AGT-002)
내 농사 품목의 농작업일정(2.8절과 같은 자료)을 오늘 기준으로 늘어놓는다. LLM 없음. **200**
```json
{ "data": { "farm": { "id": 2, "item_id": 10, "item_name": "사과", "...": "내 농사 모양" }, "available": true,
    "now": [ {"task": "자발휴면", "kind": "생육 단계", "period": "11월 중순~12월 하순"} ],
    "upcoming": [ {"task": "정지, 전정", "kind": "농작업", "period": "1월 하순~2월 하순", "slots_ahead": 4} ] },
  "meta": { "today": "2026-12-11", "source": "농촌진흥청 농사로 농작업일정", "license": "이용허락범위 제한 없음" } }
```
- `now`: 오늘이 기간 안에 있는 행 전부(농작업·생육 단계·주의 시기). 농작업이 먼저 온다.
- `upcoming`: 앞으로 1년 안에 시작하는 **농작업**, 가까운 순. `slots_ahead`는 시작까지 남은 칸 수(1칸 = 상·중·하순 하나, 약 10일).
- 일정이 없는 품목은 `available: false`, `now`·`upcoming`은 `[]`, `meta.message`에 안내 문장.

**오류**: `404 NOT_FOUND`

#### `GET /api/farms/{id}/plan` — 이번 주 계획 (REQ-AGT-011, 2026-12-21 추가)
이번 주(월~일, 한국 날짜) 계획. LLM을 부르지 않고 저장된 것만 읽는다. 계획은 그 주 첫 오늘 할 일을 만들 때(`POST /api/farms/{id}/brief` 또는 아침 배치) 함께 만들어진다. **200**
```json
{ "data": { "farm": { "id": 2, "...": "내 농사 모양" },
    "plan": { "week_start": "2026-12-14", "week_end": "2026-12-20", "status": "OK",
      "summary": "이번 주는 전정을 시작하고 한파에 대비하세요.", "created_at": "2026-12-14T07:31:02+09:00",
      "items": [
        { "id": 7, "title": "정지·전정을 시작하세요", "reason": "농작업일정에서 12월 상순부터 하는 작업입니다.",
          "sources": [ {"title": "사과 농작업일정 (12월 14일(월) 기준)", "source_label": "농촌진흥청 농사로 농작업일정", "url": "", "source_type": "farm_schedule"} ],
          "window_start": "2026-12-15", "window_end": "2026-12-18", "state": "PLANNED", "carried_count": 0 } ] } },
  "meta": { "today": "2026-12-16" } }
```
- `plan`: 이번 주 것이 아직 없으면 `null`.
- `status`: `OK`(에이전트가 만듦) · `FALLBACK`(LLM이 실패해 농작업일정의 지금 작업과 지난주 못 끝낸 일로 만듦).
- `items`: 최대 7개. 모든 항목에 근거가 있다. `window_start`~`window_end`는 서버가 검증한 권장 시기다: 계획한 날 ~ 그 주 일요일 안 (LLM이 낸 날짜가 그 밖이거나 지난 날짜면 그 항목은 저장하지 않는다).
- `state`: `PLANNED` 할 예정 · `DONE` 끝냄 · `SKIPPED` 건너뜀 · `CARRIED` 권장 시기가 지나 다음 주로 넘김. 오늘 할 일을 체크·건너뛰면 같이 바뀐다.
- `carried_count`: 지난주에서 넘어온 횟수 (`0` = 이번 주 처음, 두 번까지 넘긴다).
- 약제 사용량은 `[사용량: 등록 기준 확인]`으로 바뀌어 온다 (REQ-CHT-005).

**오류**: `404 NOT_FOUND`

#### `GET /api/farms/{id}/log` — 농사 일지 달력 (REQ-AGT-012, 2026-12-21 추가)
한 달 동안 날짜마다 한 일·건너뛴 일·못 한 일. LLM 없음, 저장된 것만 읽는다.
| 쿼리 | 필수 | 설명 |
|---|---|---|
| `month` | X | `YYYY-MM`, 2000~2100년. 생략하면 이번 달(한국 날짜) |

**200** (기록이 있는 날만, 날짜 순)
```json
{ "data": { "farm": { "id": 2, "...": "내 농사 모양" }, "month": "2026-12",
    "days": [
      { "date": "2026-12-20",
        "done": [ {"title": "전정 도구를 점검하세요", "task_key": "전정"} ],
        "skipped": [ {"title": "관수하세요", "task_key": "관수"} ],
        "missed": [ {"title": "낙엽을 치우세요", "state": "OPEN", "carried": true} ],
        "open": [] } ] },
  "meta": { "today": "2026-12-21" } }
```
- `done`·`skipped`: 농사 일지(`farm_log`)에서 그날(`log_date`) 끝냄·건너뜀으로 남은 일. 체크한 날 기준이다.
- `missed`: 그날 할 일(`daily_todo`) 중 체크하지 않았거나(`OPEN`) 내일로 미룬(`POSTPONED`) 일. 오늘보다 앞선 날만. `carried`가 `true`면 다음 할 일로 넘어간 일이다 (REQ-AGT-010).
- `open`: 오늘 할 일 중 아직인 일 (오늘은 하루가 남아 못 한 일로 보지 않는다). 다른 날은 `[]`.

**오류**: `400 VALIDATION_ERROR`(`month` 형식이 틀리거나 2000~2100년 밖), `404 NOT_FOUND`

#### `GET /api/briefs/today` — 오늘 할 일 (REQ-AGT-003)
내 농사마다 오늘(한국 날짜)의 할 일 묶음. 등록한 순서. LLM을 부르지 않고 저장된 것만 읽는다. **200**
```json
{ "data": [
    { "farm": { "id": 2, "item_id": 10, "item_name": "사과", "...": "내 농사 모양" },
      "brief": { "date": "2026-12-14", "status": "OK", "summary": "한파에 대비하고 저장 사과 출하 시기를 살펴보세요.",
        "created_at": "2026-12-14T05:00:12+09:00",
        "todos": [
          { "id": 31, "title": "나무 밑동을 짚이나 보온재로 싸 주세요", "reason": "내일 최저 기온이 -8도로 예보됐습니다.",
            "sources": [ {"title": "경상북도 안동시 날씨와 3일 예보", "source_label": "기상청 초단기실황·단기예보", "url": "", "source_type": "weather"} ],
            "done": false, "done_at": null, "state": "OPEN", "carry_count": 0, "prompt": null, "window_end": null } ] } } ],
  "meta": { "today": "2026-12-14", "disclaimer": "…참고 정보입니다…" } }
```
- `brief`: 아직 만들어지지 않았으면 `null` (아침 배치 전, 오늘 등록한 내 농사). 이때 화면은 아래 `POST`로 한 번 만든다.
- `status`: `OK`(에이전트가 만듦) · `FALLBACK`(LLM 호출이 실패해 도구 결과만으로 만든 기본 할 일).
- `todos`: 최대 5개, 보여 줄 순서대로. 새로 할 일이 없으면 `[]`이고 `summary`에 안내 문장이 온다. 순서는 지난날에서 넘어온 일(REQ-AGT-010) → 이번 주 계획에서 오늘이 권장 시기에 든 일(REQ-AGT-011) → 에이전트가 오늘 새로 만든 일.
- `window_end`: 주간 계획에서 나온 할 일이면 권장 시기의 끝 날짜(`YYYY-MM-DD`), 아니면 `null` (2026-12-21 추가). 화면은 "12월 18일까지"로 보여 준다.
- `state`: `OPEN` 아직 · `DONE` 끝냄 · `SKIPPED` 건너뜀 · `POSTPONED` 내일로 미룸. `done`은 `state == "DONE"`과 같다 (예전 화면 호환).
- `carry_count`: 넘어온 횟수. `0`이면 오늘 새로 만든 일, `1`이면 어제부터.
- `prompt`: 화면이 물어볼 것. `null` · `ASK_DONE`(처음 넘어온 일: "어제 하셨나요?") · `CONFIRM`(두 번 이상 넘어온 일: "미룰까요 / 건너뛸까요?"). 회원이 미룸을 고른 일은 다시 묻지 않는다(`null`).
- 넘기는 규칙(서버, LLM 없음): 가장 최근 지난 날의 `OPEN`·`POSTPONED` 할 일을 오늘로 복사한다. 한 할 일은 한 번만 넘어간다. `OPEN`인 채로 세 번 넘어온 일과, 제목에 날짜가 박힌 `OPEN` 일(`12월 7주`·`12월 7일 주`·`12월 20일`·오늘·내일·모레·이번 주)은 넘기지 않는다 (그날 할 일이라서. 회원이 미룬 일은 넘긴다). 주간 계획에서 나온 일은 제목 대신 권장 시기로 정한다: 오늘이 `window_end` 이하면 넘기고(미룸·세 번 규칙은 같다), 지났으면 넘기지 않는다(다음 주 계획 맨 앞으로 들어간다). LLM이 실패해 `FALLBACK`이어도 넘어온 일과 계획 항목은 들어간다.
- LLM 실패 때 자료로 만든 특보 대응·판매 추천 할 일은 원본 자료의 유효 기간(`daily_todo.valid_until`: 특보 발표일 + 6일, 판매 추천은 마지막 대상 주의 일요일 또는 정산일 + 6일)으로 넘긴다. 제목 속 발표일·기준 주는 보여 주기용이라 위의 제목 날짜 규칙을 쓰지 않는다. 기간이 지난 자료로는 넘기지도 새로 만들지도 않는다 (2026-12-21, REQ-AGT-010).
- `sources`: 이 할 일이 나온 근거. `source_type`은 `farm_schedule`·`weekly_farm_info`·`weather`·`alert`·`price_fact`·`recommendation`. 근거가 없는 할 일은 없다.
- 약제 사용량은 채팅과 같이 `[사용량: 등록 기준 확인]`으로 바뀌어 온다 (REQ-CHT-005).

#### `POST /api/farms/{id}/brief` — 오늘 할 일 만들기
오늘 것이 없을 때만 에이전트를 돌려 만든다(수 초 걸린다). 이미 있으면 다시 만들지 않고 그대로 돌려준다 (비용 보호: 내 농사 하나에 하루 한 번).
같은 내 농사를 다른 탭·아침 배치가 동시에 만들고 있으면 그것이 끝나기를 기다렸다가(최대 120초) 만든 것을 돌려준다. LLM은 한 번만 부른다 (2026-12-21 추가, MySQL 이름 잠금).
**201**(새로 만듦) 또는 **200**(이미 있음·다른 요청이 만듦) `data` = 위 `brief` 모양. **오류**: `404 NOT_FOUND`, `503 SERVICE_UNAVAILABLE`(다른 요청이 120초 넘게 만들고 있음)

#### `PATCH /api/todos/{id}` — 할 일 체크·건너뜀·미룸 (REQ-AGT-004, 010)
| 본문 | 필수 | 설명 |
|---|---|---|
| `state` | 둘 중 하나 | `DONE` 끝냄 · `OPEN` 되돌리기 · `SKIPPED` 건너뜀 · `POSTPONED` 내일로 미룸 (2026-12-21 추가) |
| `done` | 둘 중 하나 | 예전 방식. `true` = `DONE`, `false` = `OPEN`. `state`가 있으면 `state`를 따른다 |

- `DONE`·`SKIPPED`로 바꾸면 농사 일지(`farm_log`, source `AUTO`)에 오늘 날짜(체크한 시각의 한국 날짜)로 남고, `OPEN`·`POSTPONED`로 바꾸면 그 일지를 지운다. 같은 값으로 다시 보내도 일지는 한 건이다.
- 주간 계획에서 나온 할 일이면 그 계획 항목의 `state`도 `DONE`·`SKIPPED`로, 되돌리면 `PLANNED`로 바뀐다 (이미 다음 주로 넘긴 `CARRIED`는 그대로).

**200** `data` = 할 일 한 건(`todos`의 원소 모양). 남의 할 일은 `404`. **오류**: `400 VALIDATION_ERROR`(둘 다 없음, 없는 `state`), `404 NOT_FOUND`

#### `POST /api/todos/{id}/explain` — 할 일 방법 설명 (REQ-AGT-006)
할 일을 누르면 그 일을 **어떻게 하는지** 재배 자료(RAG)에서 찾아 쉬운 말로 설명한다. 본문 없음. 남의 할 일은 `404`. **200**
```json
{ "data": { "todo_id": 31, "title": "나무 밑동을 짚이나 보온재로 싸 주세요",
    "explanation": "1. 밑동에서 첫 가지까지 짚이나 보온재를 감습니다.[근거 1]\n2. ...",
    "terms": [ {"term": "동해", "definition": "겨울 추위로 작물이 입는 피해", "source": "농촌진흥청 농업용어사전", "url": "..."} ],
    "sources": [ {"n": 1, "title": "사과 동해 예방", "source_label": "농촌진흥청 ...", "url": "", "source_type": "nongsaro_tech"} ],
    "cached": false, "disclaimer": "…참고 정보입니다…" },
  "meta": { "remaining_today": 18 } }
```
- 검색: 할 일 **제목(작업 이름)** 으로 내 농사 품목의 자료를 찾는다 (근거 최대 6개. 2026-12-13: 이유는 검색에 넣지 않는다. 이유에 나온 날씨·재해 자료가 근거로 올라오던 문제). 특정 농가를 상담한 사례(`source_type`이 `fieldqna`·`fieldtech`)는 방법 설명의 근거로 쓰지 않는다 (그 농가에만 해당하는 처방이 일반 방법처럼 나가던 문제. 채팅 검색은 그대로 쓴다). 남은 근거 중 제목의 작업을 가리키는 말(조사·"~하세요"·작물 이름을 뗀 말)의 절반 이상이 제목·본문에 나오는 것만 고르고(띄어쓰기 차이는 무시), 그중 앞에서 6개를 쓴다. 근거 번호는 검색 결과의 번호 그대로라 건너뛸 수 있다. 남는 근거가 없으면 자료 없음으로 답한다 (LLM을 부르지 않는다).
- LLM은 같은 호출에서 먼저 `relevant`(이 할 일의 방법이 실제로 적힌 근거 번호)를 고르고, 그 근거만으로 순서대로 설명하며 단계마다 `[근거 n]`을 붙인다 (최대 6단계, 근거에 있는 만큼만). 서버는 `relevant`에 든 번호만 유효한 번호로 본다 (비었거나 형식이 틀리면 자료 없음). 그 밖의 번호는 지우고, **유효한 근거 번호가 없는 단계는 빼고** 번호를 다시 매긴다. 약제를 쓰는 할 일이 아니면(제목으로 판단) "등록된 사용 기준을 확인하세요" 같은 안내 문장을 지우고, 안내만 있던 단계는 뺀다 (공통 `disclaimer`가 이미 알려 준다). `sources`에는 **인용된** 근거만 온다 (채팅과 같다, REQ-CHT-003).
- `terms`: 설명에 나온 어려운 농업 용어 최대 3개. 뜻은 LLM이 쓰지 않고 용어 풀이(2.8 `glossary`: 농업용어사전 → 위키백과)에서 찾은 것만 넣는다. 못 찾은 용어는 뺀다 (없으면 `[]`).
- 약제 사용량은 `[사용량: 등록 기준 확인]`으로 바뀐다 (REQ-CHT-005).
- 자료가 없으면 `explanation: null`, `terms`·`sources`는 `[]`, `data.message`에 안내 문장이 온다. 이때는 LLM을 부르지 않고 한도도 쓰지 않는다. 근거가 가격·판매 추천뿐인 할 일(`source_type`이 `price_fact`·`recommendation`뿐)도 재배 자료로 설명할 것이 없어, 검색 없이 판매 추천 화면을 안내하는 문장만 준다.
- 자료는 찾았지만 LLM이 근거를 대지 못하면 같은 모양(`explanation: null` + `message`)으로 답하고, 이때는 LLM을 불렀으므로 한도를 쓴다.
- **채팅 한도에 포함된다** (REQ-NFR-008): 설명 1번 = 질문 1번. 대화 기록(`/api/chat/sessions`)에 `[할 일 설명]`으로 남는다. 실패하면(`502`·`503`·`504`·500) 그 기록을 지워 한도를 돌려준다 (증상 진단과 같다).
- 같은 할 일을 다시 누르면 저장해 둔 설명을 준다 (`cached: true`, 하루 보관). 이때는 한도를 쓰지 않는다.

**오류**: `401`, `403 CSRF_FAILED`, `404 NOT_FOUND`, `429 CHAT_DAILY_LIMIT`(2.7과 같다), `502 UPSTREAM_ERROR`, `503 SERVICE_UNAVAILABLE`, `504 UPSTREAM_TIMEOUT`

---

### 2.12 커뮤니티 (읽기는 전체, 쓰기는 회원)

회원끼리 소통하는 게시판 두 개 (2026-12-21 추가, REQ-COM-001~004). `board`: `FREE`(자유) · `SUGGEST`(건의사항).
읽기(목록·상세)는 비회원도 된다. 쓰기는 로그인 필요(`401 NOT_AUTHENTICATED`)이고 CSRF가 필요하다.
글은 모두 공개라 존재를 숨기지 않는다. 없는 글·댓글은 `404 NOT_FOUND`.
- 남의 글을 고치거나 지우면 `403 FORBIDDEN`, 남의 댓글을 지우면 `403 FORBIDDEN`
- 댓글 수정 API는 없다 (`PATCH /api/community/comments/{id}`는 `405 METHOD_NOT_ALLOWED`)
- 관리자 = Django `is_staff`. 관리자는 남의 글·댓글을 지울 수 있고(운영), 건의사항에 상태와 답변을 단다. **남의 글 원문(제목·본문)은 고칠 수 없다**
- 커뮤니티 글·댓글은 Django 관리 화면(`/admin`)에 올리지 않는다 (관리 화면으로 원문·글쓴이·게시판을 바꿔 위 규칙을 우회하지 못하게, 2026-12-21)

| 화면 | REQ |
|---|---|
| 커뮤니티 글 목록 (SCR-020) | REQ-COM-001, 004 |
| 글 상세 (SCR-021) | REQ-COM-001~004 |
| 글 쓰기·수정 (SCR-022) | REQ-COM-001, 002 |

- `author`: 글쓴이 표시 이름. 로그인 아이디를 그대로 보여 주지 않으려고 앞 일부만 보이고 나머지는 `*`로 가린다(예: `plan_test` → `pla******`). 관리자가 쓴 글·댓글은 `운영자`.
- `is_mine`: 지금 로그인한 회원이 쓴 것인지 (비회원은 늘 `false`). `can_delete`: 내 것이거나 내가 관리자면 `true`. 화면이 수정·삭제 버튼을 보일지 정할 때 쓴다. `can_answer`(상세만): 건의사항 글이고 내가 관리자면 `true`. 화면이 상태·답변 입력 칸을 보일지 정할 때 쓴다.
- 건의사항 `status`: `RECEIVED`(접수) · `REVIEWING`(검토 중) · `DONE`(반영) · `HOLD`(보류). 새 건의는 `RECEIVED`. 자유 글은 `status`·`status_label`·`answer`·`answered_at`이 `null`.

#### `GET /api/community/posts` — 글 목록 (전체)
쿼리: `board`(필수, `FREE`·`SUGGEST`), `page`, `size`(1.3절). 최신순. 값이 잘못되면 `400 INVALID_PARAMETER`. **200**
```json
{ "data": [ { "id": 12, "board": "SUGGEST", "title": "가격 차트를 크게 보고 싶어요", "author": "pla******",
    "comment_count": 2, "status": "RECEIVED", "status_label": "접수", "has_answer": false,
    "created_at": "2026-12-21T10:00:00+09:00" } ],
  "meta": { "page": 1, "size": 20, "total": 1 } }
```

#### `POST /api/community/posts` — 글 쓰기 (회원)
| 본문 | 필수 | 설명 |
|---|---|---|
| `board` | O | `FREE`·`SUGGEST` |
| `title` | O | 1~100자 (앞뒤 공백 제거) |
| `content` | O | 1~5,000자 |

**201** `data` = 글 상세 모양. **오류**: `400 VALIDATION_ERROR`(`details`에 필드별), `401`

#### `GET /api/community/posts/{id}` — 글 상세 (전체)
**200**
```json
{ "data": { "id": 12, "board": "SUGGEST", "title": "가격 차트를 크게 보고 싶어요", "content": "휴대폰에서 ...",
    "author": "pla******", "is_mine": true, "can_delete": true, "can_answer": false,
    "status": "DONE", "status_label": "반영", "answer": "다음 배포에 반영했습니다.",
    "answered_at": "2026-12-22T09:00:00+09:00",
    "created_at": "2026-12-21T10:00:00+09:00", "updated_at": "2026-12-22T09:00:00+09:00",
    "edited_at": "2026-12-21T10:05:00+09:00",
    "comments": [ { "id": 3, "content": "저도요", "author": "abc***", "is_mine": false, "can_delete": false,
        "created_at": "2026-12-21T11:00:00+09:00" } ] } }
```
- `comments`: 오래된 순, 페이지 없음. **오류**: `404`
- `edited_at`: 글쓴이가 제목·본문을 실제로 바꾼 마지막 시각. 고친 적 없으면 `null`. 화면의 "수정됨"은 이 값으로 정한다. 관리자의 상태·답변 저장이나 같은 내용 다시 저장은 바꾸지 않는다 (2026-12-21 추가)
- `updated_at`: 글이 마지막으로 바뀐 시각 (상태·답변 포함)

#### `PATCH /api/community/posts/{id}` — 글 수정 (글쓴이만)
`title`, `content`만 바꿀 수 있다. 둘 중 하나는 있어야 하고, 길이 규칙은 쓰기와 같다. 그 밖의 필드(`board`·`status`·`answer` 등)는 무시하며, 그것만 보내거나 빈 본문(`{}`)이면 `400 VALIDATION_ERROR`.
내용이 그대로면 저장하지 않는다(`edited_at`도 그대로). 제목·본문만 저장하므로 같은 때 관리자가 저장한 상태·답변을 덮어쓰지 않는다.
**200** `data` = 글 상세 모양. **오류**: `400`, `401`, `403 FORBIDDEN`(남의 글. 관리자도 남의 글은 못 고친다), `404`(없거나 그사이 지워진 글)

#### `DELETE /api/community/posts/{id}` — 글 삭제 (글쓴이·관리자)
댓글도 같이 지워진다. **204**. **오류**: `401`, `403`, `404`

#### `PATCH /api/community/posts/{id}/answer` — 건의사항 상태·답변 (관리자)
| 본문 | 필수 | 설명 |
|---|---|---|
| `status` | X | `RECEIVED`·`REVIEWING`·`DONE`·`HOLD` |
| `answer` | X | 0~2,000자. 빈 문자열이면 답변을 지운다 |

둘 중 하나는 있어야 한다. 답변을 새로 쓰거나 바꾸면 `answered_at`이 지금 시각이 된다. 상태·답변만 저장하므로 같은 때 글쓴이가 고친 제목·본문을 덮어쓰지 않고, `edited_at`도 바꾸지 않는다. **200** `data` = 글 상세 모양. **오류**: `400`(자유 글이거나 값이 틀림), `401`, `403`(관리자가 아님), `404`

#### `POST /api/community/posts/{id}/comments` — 댓글 쓰기 (회원)
본문 `content`(1~1,000자). **201** `data` = 댓글 모양(상세의 `comments` 한 줄). **오류**: `400`, `401`, `404`

#### `DELETE /api/community/comments/{id}` — 댓글 삭제 (글쓴이·관리자)
**204**. **오류**: `401`, `403`, `404`

- 신고·금칙어·좋아요·사진 첨부는 하지 않는다 (2026-12-21 범위 결정. 운영은 관리자 삭제로 한다).

---

### 2.13 운영 (관리자 전용)

#### `GET /api/ops/collect-status` — 수집 상태
| 인증 | 화면 | REQ |
|---|---|---|
| 관리자(`is_staff`) | SCR-023 | REQ-OPS-001 |

**200**
```json
{
  "data": {
    "sources": [
      { "source": "at_settle", "label": "aT 정산", "status": "fail", "target_date": "2026-12-21",
        "started_at": "2026-12-22T07:00:03+09:00", "finished_at": "2026-12-22T07:01:10+09:00",
        "row_count": 0, "last_success_at": "2026-12-21T07:04:00+09:00", "calls_today": 320 }
    ],
    "usage": [{ "label": "aT 정산", "used": 320, "limit": 10000 }],
    "failures": [
      { "id": 901, "source": "at_settle", "label": "aT 정산", "status": "fail", "target_date": "2026-12-21",
        "started_at": "2026-12-22T07:00:03+09:00", "finished_at": "2026-12-22T07:01:10+09:00",
        "row_count": 0, "error_msg": "HttpError: 접속 실패 ..." }
    ]
  },
  "meta": { "as_of": "2026-12-22T14:00:00+09:00", "failure_days": 7, "failure_total": 1 }
}
```
- **마지막·최근의 기준:** 시작이 아니라 **끝난 시각**(`finished_at`, 비어 있으면 `started_at`)이다. 같은 시각이면 `id`가 큰 쪽이 나중이다. 수집기는 끝난 뒤 기록을 한 줄 남기므로, 먼저 시작해 늦게 끝난 실행이 마지막 실행이다. `sources`(`last_success_at` 포함)·`failures`에 똑같이 적용한다
- `sources`: `collect_log`의 출처마다 마지막 실행 하나. 마지막 실행이 성공이 아닌 출처가 먼저, 그 안에서는 최근 순. `status`: `success` · `partial`(일부 실패) · `fail`. 한 번도 성공하지 않았으면 `last_success_at`은 `null`
- `usage`: 하루 한도가 확인된 API만(REQ-NFR-009). 오늘은 한국 날짜다. aT 정산은 주산지 계산(`producing_area`)이 쓴 호출도 더한다
- `failures`: 최근 7일에 끝난 `fail`·`partial` 최신 20건, 전체 수는 `meta.failure_total`. `error_msg`는 비밀 값(API 키·토큰·비밀번호·인증 헤더. `키=값`, JSON(배열·객체 값 포함), URL 인코딩 형태)을 `***`로 가린 뒤 500자까지. 값의 끝이 분명하지 않으면 그 줄의 나머지까지 가린다
**오류**: `401 NOT_AUTHENTICATED`, `403 FORBIDDEN`(관리자가 아님)

#### `GET /api/ops/members` — 회원 목록
| 인증 | 화면 | REQ |
|---|---|---|
| 관리자(`is_staff`) | SCR-024 | REQ-OPS-003 |

쿼리: `q`(아이디 일부, 대소문자 구분 없음), `status`(`all` 기본 · `active` · `suspended`), `page`·`size`(1.3절). 최근 가입 순.

**200**
```json
{
  "data": [
    { "id": 12, "username": "farmer01", "email": "fa***@example.com", "sido": "충남", "sigungu": "천안시",
      "date_joined": "2026-12-01T09:00:00+09:00", "last_login": "2026-12-22T08:10:00+09:00",
      "is_active": true, "is_admin": false }
  ],
  "meta": { "page": 1, "size": 20, "total": 1, "new_days": 7,
            "summary": { "total": 41, "new": 5, "suspended": 1 } }
}
```
- `email`은 앞 두 글자까지만 보낸다(두 글자 이하면 한 글자 이상 가린다). 등록하지 않았거나 이메일 모양이 아니면 빈 문자열. 로그인한 적이 없으면 `last_login`은 `null`, 프로필이 없는 계정은 `sido`·`sigungu`가 `null`
- `is_active: false`가 이용 정지다. `is_admin: true`(관리자·슈퍼유저)는 정지할 수 없다
- `summary`는 검색 조건과 관계없이 전체 회원 기준이다. `total`(목록)은 검색 조건에 맞는 수

**오류**: `400 INVALID_PARAMETER`, `401`, `403`

#### `PATCH /api/ops/members/{id}` — 이용 정지·해제 (관리자, SCR-024, REQ-OPS-004)
본문 `{ "is_active": false }`(정지) 또는 `true`(해제). **200** `data` = 회원 목록의 한 줄.
정지하면 로그인해 있던 세션도 다음 요청부터 `401`이다. 글·댓글·기록은 그대로 둔다. 세션을 지우지는 않으므로, 만료 전에 풀면 다시 로그인하지 않아도 된다.
**오류**: `400 VALIDATION_ERROR`, `401`, `403`, `404`, `409 ADMIN_MEMBER`(관리자·슈퍼유저는 바꿀 수 없음)

---

## 3. 2주차 이후 API (주소 목록)

상세는 해당 주차 시작 전에 이 문서에 추가한다.

| 메서드 | 주소 | 인증 | 설명 | 화면 | REQ | 주차 |
|---|---|---|---|---|---|---|
| GET | `/api/sales` | 회원 | **(2.6에 상세)** 판매 기록 목록 (기간 필터, 평균 대비 %) | SCR-006 | REQ-SAL-001, 002 | 2 |
| GET | `/api/sales/summary` | 회원 | **(2.6에 상세)** 판매 성적 리포트 (월별·시장별 평균 대비 %, 물량 가중) | SCR-006 | REQ-SAL-005 | 4 |
| POST | `/api/sales` | 회원 | **(2.6에 상세)** 판매 기록 추가 | SCR-007 | REQ-SAL-001 | 2 |
| PATCH | `/api/sales/{id}` | 회원 | **(2.6에 상세)** 판매 기록 수정 | SCR-007 | REQ-SAL-001 | 2 |
| DELETE | `/api/sales/{id}` | 회원 | **(2.6에 상세)** 판매 기록 삭제 | SCR-007 | REQ-SAL-001 | 2 |
| GET | `/api/forecasts` | 전체 | **(2.5에 상세)** 주간 예측 (item_id, market_id) — 예측값·80% 구간·명절 주의 | SCR-003, 005 | REQ-PRD-001~003 | 2 |
| GET | `/api/forecasts/history` | 전체 | **(2.5에 상세)** 예측 성적표 (item_id, market_id) — 지난 예측·실제 주평균가·오차·범위 적중 | SCR-004, SCR-005 | REQ-PRD-005 | 4 |
| GET | `/api/forecasts/backtest` | 전체 | **(2.5에 상세)** 검증 예측 (item_id, market_id, from) — 서비스 예측이 없던 기간의 1주 앞 예측 | SCR-004 | REQ-PRD-005 | 5 |
| POST | `/api/recommendations` | 회원 | **(2.5에 상세)** 판매 추천 계산 (품목·물량·시기·비용) | SCR-005 | REQ-REC-001~006 | 2 |
| POST | `/api/recommendations/now` | 전체 | **(2.5에 상세)** 전국 시장 "지금 팔면" 실수령액 (비회원은 분당 20회) | SCR-003, SCR-005 | REQ-REC-007 | 2 |
| GET | `/api/alerts` | 회원 | 알림 목록 (`unread=true` 필터) | SCR-003, 008 | REQ-ALT-003 | 3 |
| GET | `/api/alerts/{id}` | 회원 | 알림 상세 + 대응 체크리스트 | SCR-009 | REQ-ALT-002 | 3 |
| PATCH | `/api/alerts/{id}/read` | 회원 | 읽음 처리 | SCR-009 | REQ-ALT-003 | 3 |
| GET | `/api/cases` | 전체 | **(2.4에 상세)** 과거 사례 (item_id, event_type) | SCR-010 | REQ-HIS-001, 002 | 3 |
| GET | `/api/search` | 전체 | **(2.9에 상세)** 통합 검색 (`type`: item·market·press) | SCR-014 | REQ-SRC-001, 002 | 3 |
| GET | `/api/notices` | 전체 | 시장 공지 (선택) | SCR-014 | REQ-SRC-003 | 3 |
| POST | `/api/chat/messages` | 회원 | **(2.7에 상세)** 질문 보내기 → 스트리밍 응답(SSE: 진행 상태 → 답변 → 출처) | SCR-011 | REQ-CHT-001~007 | 4 |
| GET | `/api/chat/sessions` | 회원 | **(2.7에 상세)** 이전 대화 목록 | SCR-011 | REQ-CHT-008 | 4 |
| GET | `/api/chat/sessions/{id}` | 회원 | **(2.7에 상세)** 대화 내용 | SCR-011 | REQ-CHT-008 | 4 |
| DELETE | `/api/chat/sessions/{id}` | 회원 | **(2.7에 상세)** 대화 삭제 | SCR-011 | REQ-CHT-008 | 4 |
| GET | `/api/farming/monthly` | 전체 | **(2.8에 상세)** 이번 달 할 일 (item_id, month) | SCR-003, 012 | REQ-RAG-002 | 4 |
| GET | `/api/farming/calendar` | 전체 | **(2.8에 상세)** 연간 작업 일정 | SCR-012 | REQ-RAG-003 | 4 |
| GET | `/api/farming/summary` | 전체 | **(2.8에 상세)** 품목 요약 | SCR-012 | REQ-RAG-006 | 4 |
| GET | `/api/farming/guide` | 전체 | **(2.8에 상세)** 처음 할 일 요약 (선택) | SCR-012 | REQ-RAG-004 | 4 |
| GET | `/api/farming/search` | 전체 | **(2.8에 상세)** 조건 탐색 ("봄에 심는 채소") | SCR-012 | REQ-RAG-005 | 4 |
| GET | `/api/farming/glossary` | 전체 | **(2.8에 상세)** 용어 풀이 (농업용어사전 → 위키백과) | SCR-012, 011 | REQ-RAG-007 | 4 |
| GET | `/api/farming/weekly` | 전체 | **(2.8에 상세)** 이번 주 농사 정보 (주간농사정보 요약, item_id 선택) | SCR-003, 012 | REQ-RAG-008 | 4 |
| GET | `/api/weather/current` | 회원 | **(2.10에 상세)** 내 위치의 현재 날씨 (기상청 초단기실황) | SCR-003 | REQ-HOM-002 | 3 |
| POST | `/api/farming/diagnose` | 회원 | **(2.8에 상세)** 증상 진단 (채팅 한도에 포함) | SCR-013 | REQ-RAG-001 | 4 |
| GET | `/api/prices/retail` | 전체 | KAMIS 도·소매 참고 가격 (선택) | SCR-004 | REQ-PRC-006 | 12월 |
| POST | `/api/sales/ocr` | 회원 | 정산서 사진 → 입력값 추출 (선택) | SCR-007 | REQ-SAL-004 | 12월 |
| POST | `/api/price-alerts` | 회원 | 목표가격 알림 설정 (선택) | SCR-008 | REQ-ALT-007 | 12월 |

---

## 4. 프론트 연결 메모 (김기현)

- axios 기본 설정: `baseURL: '/api'`, `withCredentials: true`, `xsrfCookieName: 'csrftoken'`, `xsrfHeaderName: 'X-CSRFToken'`
- 앱 시작: `GET /api/auth/csrf` → `GET /api/users/me` (200 = 로그인, 401 = 비로그인)
- 응답 인터셉터에서 상태 코드로 공통 처리
  - `401` → 로그인 화면
  - `403 CSRF_FAILED` → csrf 재발급 후 한 번 재시도
  - `429` → `retry_after_seconds` 안내
  - `5xx` → "잠시 후 다시 시도" 토스트
  - `400 VALIDATION_ERROR` → 화면에서 `details`를 입력칸별로 표시

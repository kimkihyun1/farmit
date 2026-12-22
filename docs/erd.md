# 팜잇(FarmIt) ERD

| 항목 | 내용 |
|---|---|
| 버전 | 0.2 (초안) |
| 작성일 | 2026-10-31 |
| 수정일 | 2026-11-06 (0.2: `warning_zone` 추가, `special_event`·`alert` 1주차로 당겨 구현, `weather_warning.source_key`에 단계 추가) |
| DB | MySQL 8 (utf8mb4) |

- **1주차 테이블**은 컬럼·키까지 확정, 나머지는 주요 컬럼만 적었다. 해당 주차에 상세화한다.
- 가격은 모두 **원/kg**으로 바꿔 저장한다. aT 원본(포장 단위 가격)은 HDFS에 그대로 보관한다.
- 시장·품목은 코드 테이블로 관리하고 코드에 고정하지 않는다 (REQ-NFR-010).
- 회원 계정은 Django 기본 `auth_user`를 쓴다 (비밀번호 해시 저장, REQ-NFR-004).
- 재배·병해충 문서(RAG)와 보도자료는 MySQL이 아니라 **Elasticsearch 인덱스**로 관리한다 (6절).

---

## 1. 전체 구성

```mermaid
erDiagram
  auth_user ||--|| user_profile : ""
  auth_user ||--o{ user_interest_item : ""
  auth_user ||--o{ user_interest_market : ""
  auth_user ||--o{ sale_record : ""
  auth_user ||--o{ alert : ""
  auth_user ||--o{ chat_session : ""
  auth_user ||--o{ price_alert : ""
  auth_user ||--o{ my_farm : ""

  item ||--o{ user_interest_item : ""
  market ||--o{ user_interest_market : ""
  item ||--o{ settle_price : ""
  item ||--o{ auction_trade : ""
  item ||--o{ realtime_price : ""
  item ||--o{ forecast : ""
  item ||--o{ forecast_backtest : ""
  item ||--o{ sale_record : ""
  item ||--o{ item_producing_area : ""
  item ||--o{ past_case : ""
  item ||--o{ import_monthly : ""
  item ||--o{ my_farm : ""
  my_farm ||--o{ daily_brief : ""
  daily_brief ||--o{ daily_todo : ""
  my_farm ||--o{ farm_log : ""
  daily_todo |o--o| farm_log : ""
  my_farm ||--o{ weekly_plan : ""
  weekly_plan ||--o{ plan_item : ""
  plan_item |o--o{ daily_todo : ""
  auth_user ||--o{ community_post : ""
  auth_user ||--o{ community_comment : ""
  community_post ||--o{ community_comment : ""

  market ||--o{ settle_price : ""
  market ||--o{ auction_trade : ""
  market ||--o{ realtime_price : ""
  market ||--o{ forecast : ""
  market ||--o{ forecast_backtest : ""
  market ||--o{ sale_record : ""
  market ||--o{ market_closure : ""

  weather_station ||--o{ weather_daily : ""
  weather_station ||--o{ item_producing_area : ""

  special_event ||--o{ alert : ""
  chat_session ||--o{ chat_message : ""
```

| 영역 | 테이블 | 주차 |
|---|---|---|
| 코드 | `market`, `item`, `weather_station`, `item_producing_area`, `holiday`, `market_closure`, `warning_zone` | 1주차 |
| 회원 | `auth_user`, `user_profile`, `user_interest_item`, `user_interest_market`(2026-11-19 추가) | 1주차 |
| 가격 | `settle_price`, `auction_trade` | 1주차 |
| 가격 | `realtime_price` | 2주차 (Flink) |
| 날씨 | `weather_daily`, `weather_warning` | 1주차 |
| 운영 | `collect_log` | 1주차 |
| 판매 | `sale_record` | 2주차 |
| 예측 | `forecast` | 2주차 (이전 예측으로 개발), 4주차 자동화 |
| 특수 상황 | `special_event`, `alert` | 1주차 (기상특보 알림부터) |
| 특수 상황 | `import_monthly`, `pest_survey`, `past_case` | 3주차 |
| 채팅 | `chat_session`, `chat_message` | 4주차 |
| 재배 | `farm_schedule` | 4주차 (구현됨, `farming` 앱) |
| 내 농사 도우미 | `my_farm`, `daily_brief`, `daily_todo`, `farm_log`, `weekly_plan`, `plan_item` | 12월 2~3주 (`agent` 앱, 2026-12-11 추가. `farm_log`·`weekly_plan`·`plan_item`은 2026-12-21) |
| 커뮤니티 | `community_post`, `community_comment` | 12월 3주 (`community` 앱, 2026-12-21 추가) |
| 선택 | `price_alert` | 12월 1주 |

---

## 2. 1주차 테이블

```mermaid
erDiagram
  auth_user ||--|| user_profile : ""
  auth_user ||--o{ user_interest_item : ""
  auth_user ||--o{ user_interest_market : ""
  item ||--o{ user_interest_item : ""
  market ||--o{ user_interest_market : ""
  item ||--o{ settle_price : ""
  market ||--o{ settle_price : ""
  item ||--o{ auction_trade : ""
  market ||--o{ auction_trade : ""
  item ||--o{ item_producing_area : ""
  weather_station ||--o{ item_producing_area : ""
  weather_station ||--o{ weather_daily : ""
  market ||--o{ market_closure : ""

  market {
    string market_id PK "aT 시장 코드"
    string name
    string sido
    decimal lat
    decimal lng
    bool is_collect
    bool is_reference
  }
  item {
    int item_id PK
    string at_code UK "aT 품목 코드"
    string name
    string category
    bool is_storable
    bool is_forecast
    bool is_hidden
    string hs_code
    string ncpms_crop_code
    string nongsaro_code
  }
  user_profile {
    int user_id PK,FK
    string sido
    string sigungu
    decimal lat
    decimal lng
    int transport_cost_per_km
    int storage_cost_per_week
    decimal loss_rate
  }
  user_interest_item {
    int user_id PK,FK
    int item_id PK,FK
  }
  user_interest_market {
    int user_id PK,FK
    varchar market_id PK,FK
  }
  settle_price {
    bigint id PK
    date trade_date
    string market_id FK
    int item_id FK
    string grade
    decimal avg_price
    decimal min_price
    decimal max_price
    decimal volume_kg
  }
  auction_trade {
    bigint id PK
    string source_key UK
    datetime auction_at
    string market_id FK
    int item_id FK
    string corp_name
    string grade
    string origin
    decimal price_per_kg
    decimal volume_kg
    datetime collected_at
  }
  weather_station {
    int station_id PK "ASOS 지점 번호"
    string name
    string sido
    decimal lat
    decimal lng
  }
  item_producing_area {
    int item_id PK,FK
    string sido PK
    string sigungu PK
    int station_id FK
    decimal volume_share
  }
  weather_daily {
    int station_id PK,FK
    date obs_date PK
    decimal avg_temp
    decimal max_temp
    decimal min_temp
    decimal rain_mm
    decimal humidity
  }
  weather_warning {
    bigint id PK
    string source_key UK
    datetime announced_at
    string region_code
    string region_name
    string warning_type
    string level
    string status
  }
  holiday {
    date holiday_date PK
    string name
  }
  market_closure {
    string market_id PK,FK
    date closure_date PK
    string reason
  }
  collect_log {
    bigint id PK
    string source
    date target_date
    datetime started_at
    datetime finished_at
    string status
    int row_count
    int api_calls
    string error_msg
  }
```

### 2.1 코드

**market** — 시장 (REQ-NFR-010)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| market_id | varchar(6) | PK | aT 시장 코드 (예: 250001) |
| name | varchar(50) | | 시장명 |
| sido | varchar(20) | | 시도 |
| lat, lng | decimal(9,6) | | 위치 (직접 입력, 거리 계산용) |
| is_collect | boolean | | 수집 대상 여부. 2026-11-18부터 전국 32곳 모두 true (실시간 경매·시장 비교·지금 팔면이 이 값으로 시장을 고른다). 전국 32곳 모두 등록 (aT 정산에 나오는 공영도매시장, 2026-11 기준. 부산국제수산은 최근 거래가 없어 뺐다) |
| is_reference | boolean | | 참고용 시장 여부 (가락) |

**item** — 품목. 출처마다 코드가 달라 한 행에 모아 둔다
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| item_id | int | PK | 자동 증가 |
| at_code | varchar(10) | UK | aT 품목 코드. 표준코드의 **대분류(`gds_lclsf_cd`) + 중분류(`gds_mclsf_cd`) 4자리** (예: 깻잎 `1011`). 소분류(품종)는 품목으로 나누지 않는다. 실시간 경매 API 응답으로 확인함. 정산 API도 포털 명세상 같은 코드 필드를 쓰지만, 정산 담당자가 실제 응답으로 확인 필요 |
| name | varchar(50) | | 품목명 |
| category | varchar(20) | | 과일·채소 등 |
| is_storable | boolean | | 저장 후 출하 시점을 고를 수 있는 품목. 기준은 "예측 범위(3~4주) 이상 저장할 수 있는가" (`docs/ml.md` 8.2). 지금 사과·감자·고구마만 true |
| is_forecast | boolean | | 가격 예측 제공 여부. 사과로 검증한 뒤 저장성 품목으로 넓힌다 (REQ-PRD-006, 지금 사과·감자·고구마). 예측 대상 판단은 이 값으로만 한다 (품목 이름·코드로 분기하지 않음) |
| is_hidden | boolean | | 품목 목록·검색(`GET /api/items`, `GET /api/search?type=item`)에서 숨길지. 이름이 `기타`인 품목(분류마다 하나씩 있어 이름만으로 무엇인지 알 수 없음)은 true. 가격 수집·저장과 `item_id`로 직접 조회하는 API는 그대로다. 관리 화면에서 바꿀 수 있다 |
| hs_code | varchar(10) | | 관세청 HS 코드 (수입량 알림) |
| ncpms_crop_code | varchar(10) | | NCPMS 작물 코드 |
| nongsaro_code | varchar(10) | | 농사로 품목 코드 |

**weather_station** — ASOS 관측소
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| station_id | int | PK | ASOS 지점 번호 |
| name | varchar(30) | | 지점명 |
| sido | varchar(20) | | 시도 |
| lat, lng | decimal(9,6) | | 위치 |

**item_producing_area** — 품목별 주산지. 정산정보 원산지로 만들고 가까운 관측소를 연결
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| item_id | int | PK, FK | 품목 |
| sido, sigungu | varchar(20) | PK | 주산지 |
| station_id | int | FK | 가장 가까운 ASOS 관측소 |
| volume_share | decimal(5,2) | | 최근 물량 비중(%) |

**holiday** — 공휴일·명절 (특일 정보)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| holiday_date | date | PK | 날짜 |
| name | varchar(30) | | 이름 (설날, 추석 등) |

**market_closure** — 시장 휴장일 (직접 입력, REQ-REC-005)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| market_id | varchar(6) | PK, FK | 시장 |
| closure_date | date | PK | 휴장일 |
| reason | varchar(50) | | 사유 |

**warning_zone** — 기상특보 구역. 특보(`weather_warning.region_code`)를 주산지·회원의 시도·시군구에 잇는다 (REQ-ALT-001)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| region_code | varchar(10) | PK | 특보구역 코드 (예: L1011400) |
| name | varchar(50) | | 구역명 (가평군, 평창군평지, 강원북부앞바다 등) |
| sido | varchar(20) | | 시도 (정식 명칭). 해상 구역은 NULL → 알림 대상 아님 |
| sigungu | varchar(20) | | 시군구. NULL이면 시도 전체 (서울동남권 같은 광역시 권역) |

- 데이터: 기상청 활용가이드 별첨 "특보구역코드안내" 엑셀 → `backend/codes/fixtures/build_warning_zone.py` → `warning_zone.json` → 마이그레이션 `codes.0007`이 넣는다 (`migrate`만 하면 채워짐)
- 평지·산지·동부 같은 하위 구역은 상위 시군구로 묶는다 (평창군평지 → 평창군). 시도는 현재 정식 명칭으로 바꾼다 (강원도 → 강원특별자치도)

**시도 표기 규칙 (모든 테이블의 `sido`).** 시도·시군구로 서로 조인하므로(특보 → 주산지·회원) 표기를 하나로 맞춘다.
- 정식 명칭을 쓴다 (강원특별자치도, 전북특별자치도, 제주특별자치도, 충청북도 …). 줄임말(경북)·옛 이름(강원도)은 쓰지 않는다.
- **예외: `전남광주통합특별시`는 쓰지 않고 `광주광역시`·`전라남도`로 나눈다.** 기상청·aT 주소는 통합 이름으로 오지만, 특보구역 코드표(`warning_zone`)가 아직 옛 구역이기 때문이다. 나누는 규칙: 두 번째 칸이 `구`로 끝나면(북구 등) 광주광역시, 시·군이면 전라남도.
- 통합 이름을 나누는 코드: `build_weather_station.py`(`weather_station`), `collectors/weather/producing_area.py`(`item_producing_area`). `warning_zone`은 원본 엑셀이 옛 이름이라 그대로 맞는다. 특보구역 코드표가 통합 구역으로 바뀌면 이 예외를 없애고 모든 테이블을 함께 바꾼다.
- `user_profile.sido`는 회원이 고르는 값이라, 화면에서 이 표기의 목록으로만 고르게 해야 특보 알림 대상과 맞는다.
- `market.sido`도 이 표기를 따른다 (`markets_collect.json`·`markets_national.json`). 울산 시장(380201)은 코드가 경남 체계지만 `울산광역시`로 둔다.

### 2.2 회원

**user_profile** — `auth_user`와 1:1 (REQ-USR-003)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| user_id | int | PK, FK | auth_user.id |
| sido, sigungu | varchar(20) | | 위치 (시군까지만, REQ-NFR-006) |
| lat, lng | decimal(9,6) | | 시군 중심 좌표 (거리 계산용). 가입·내 정보 수정 때 서버가 `sido`·`sigungu`로 채운다 (`backend/codes/fixtures/sigungu_coords.json`). 목록에 없는 곳이면 NULL |
| transport_cost_per_km | int | | 기본 운송비 (원/km) |
| storage_cost_per_week | int | | 기본 보관비 (원/주) |
| loss_rate | decimal(5,2) | | 기본 감모율(%), 기본값 0 |

**user_interest_item** — 관심 품목 (회원 : 품목 = N : M)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| user_id | int | PK, FK | 회원 |
| item_id | int | PK, FK | 품목 |

**user_interest_market** — 관심 시장 (회원 : 시장 = N : M). 시장 선택 상자의 ★로 넣고 뺀다 (최대 5개, REQ-USR-003)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| user_id | int | PK, FK | 회원 |
| market_id | varchar(6) | PK, FK | 시장 |

회원 탈퇴 시 `user_profile`, `user_interest_item`, `user_interest_market`, `sale_record`, `alert`, `chat_session`, `my_farm`을 모두 삭제한다 (REQ-USR-004). Django의 `on_delete=CASCADE`로 구현하므로 DB의 FK 제약(`DELETE_RULE`)은 `NO ACTION`이다. 탈퇴 처리는 반드시 Django ORM(`user.delete()`)으로 한다. SQL로 `auth_user`를 직접 지우지 않는다.

### 2.3 가격

**settle_price** — 정산 확정 가격. 원본을 수집기(`collectors/settle`)가 시장·품목·등급별로 모은 값 (REQ-PRC-001)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| id | bigint | PK | 자동 증가 |
| trade_date | date | UK① | 거래정산일자 |
| market_id | varchar(6) | UK①, FK | 시장 |
| item_id | int | UK①, FK | 품목 |
| grade | varchar(10) | UK① | 등급. 전 등급 합계는 `ALL` |
| avg_price | decimal(10,1) | | 물량가중 평균 (원/kg) |
| min_price, max_price | decimal(10,1) | | 최저·최고 (원/kg) |
| volume_kg | decimal(12,1) | | 거래 물량 |

- UK① = (trade_date, market_id, item_id, grade). 같은 날짜를 다시 수집해도 중복되지 않는다 (REQ-COL-008).
- 예측 품목(`item.is_forecast`)은 **국산만** 모은다 (K63, 2026-12-01): 소분류 이름(`gds_sclsf_nm`)에 "수입"이 있거나 산지(`plor_nm`) 첫 낱말이 국내 시도가 아닌 행(중국·뉴질랜드·수입산 등)은 건너뛰고 건수만 로그(`수입산`)에 남긴다. 산지가 비어 있으면 국산으로 본다. 예측 품목이 아닌 품목은 수입산도 합친다. 그래서 품목을 예측 대상으로 새로 켤 때는 그 품목의 기존 행(수입산이 섞인 값)을 지우고 과거 적재를 다시 한다 (`docs/ml.md` 7.12).
- 인덱스: (item_id, market_id, trade_date) — 기간 조회용
- 인덱스: (item_id, grade, trade_date) — 품목·등급의 가장 최근 정산일 찾기용 (시장 간 비교·"지금 팔면". 2026-11-21 T01에서 추가, REQ-NFR-001)

**auction_trade** — 실시간 경매 낙찰 건 원본 (REQ-COL-002)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| id | bigint | PK | 자동 증가 |
| source_key | varchar(64) | UK | 원본 행을 구분하는 값. 주기(3분)마다 겹쳐 받아도 중복 방지. `whsl_mrkt_cd|corp_cd|trd_clcln_ymd|auctn_seq|spm_no|scsbd_dt`의 SHA-1(40자) |
| auction_at | datetime | | 낙찰 시각 |
| market_id | varchar(6) | FK | 시장 |
| item_id | int | FK | 품목 |
| corp_name | varchar(30) | | 법인명 |
| grade | varchar(10) | | 등급. 실시간 API에는 등급이 없어 빈 문자열 `''` |
| origin | varchar(30) | | 산지 |
| price_per_kg | decimal(10,1) | | 낙찰가 (원/kg) = `scsbd_prc`(단량당 낙찰가) ÷ `unit_qty`(단위물량) |
| volume_kg | decimal(10,1) | | 물량 = `qty`(수량) × `unit_qty` |
| collected_at | datetime | | 수집 시각 |

- 인덱스: (market_id, item_id, auction_at)
- `source_key`: `auctn_seq`(경매고유번호)·`spm_no`(원표번호)만으로는 겹친다. 같은 원표가 시각을 달리해 나눠 낙찰되므로 낙찰 일시까지 합친다 (2026-11-06 실제 응답으로 확인).
- 단위(`unit_nm`)가 kg가 아니거나 `unit_qty`가 0인 건은 환산할 수 없어 저장하지 않는다. 원본(포장 단위)은 Kafka 메시지의 `raw`에 그대로 담긴다.
- `item`에 없는 품목(`at_code`)은 프로듀서가 `item`에 등록한 뒤 저장한다 (2026-11-19부터. 이름 = 중분류명, 분류 = 대분류명, `is_storable`·`is_forecast` = false, 이름이 `기타`면 `is_hidden` = true). 자동 등록 품목의 `item_id`는 10000번부터다: 초기 데이터 `backend/codes/fixtures/items.json`이 pk를 직접 적으므로(1~9999) 번호가 겹치지 않게 띄운다. 이름이 비어 등록할 수 없는 건만 저장하지 않고 로그에 건수를 남긴다.

### 2.4 날씨

**weather_daily** — ASOS 일자료 (REQ-COL-003)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| station_id | int | PK, FK | 관측소 |
| obs_date | date | PK | 관측일 |
| avg_temp, max_temp, min_temp | decimal(4,1) | | 기온 (℃) |
| rain_mm | decimal(6,1) | | 일강수량 |
| humidity | decimal(4,1) | | 평균 습도(%) |

**weather_warning** — 기상특보 이력. 최근 6일만 제공되므로 매일 쌓는다 (REQ-COL-004)
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| id | bigint | PK | 자동 증가 |
| source_key | varchar(64) | UK | 발표 시각 + 지역 + 종류 + 단계. 중복 방지. 예: `202611061200_S1151100_6_0` (API `tmFc_areaCode_warnVar_warnStress`, 시각은 API 원래 값인 KST) |
| announced_at | datetime | | 발표 시각 |
| region_code | varchar(20) | | 특보 구역 코드 |
| region_name | varchar(50) | | 구역명 |
| warning_type | varchar(20) | | 강풍·호우·한파·건조·폭풍해일·풍랑·태풍·대설·황사·폭염·열대야 |
| level | varchar(10) | | 주의보·경보·중대경보 |
| status | varchar(10) | | 발표·해제·연장·정정·변경발표·변경해제, 취소된 특보는 `취소` (알림에서 제외) |

### 2.5 운영

**collect_log** — 수집 기록 (REQ-COL-008, REQ-NFR-009). Kibana 대시보드의 원천
| 컬럼 | 타입 | 키 | 설명 |
|---|---|---|---|
| id | bigint | PK | 자동 증가 |
| source | varchar(30) | | `at_settle`, `at_auction`, `asos`, `warning` 등 |
| target_date | date | | 수집 대상 날짜 |
| started_at, finished_at | datetime | | 실행 시각 |
| status | varchar(10) | | `success`, `fail`, `partial` |
| row_count | int | | 저장 건수 |
| api_calls | int | | API 호출 수 (일일 한도 확인) |
| error_msg | text | | 실패 사유 |

### 2.6 구현 규칙 (Django 모델)

위 표가 정하지 않은 부분을 Django 모델에서 이렇게 정했다. 테이블은 앱별로 나눠 두었다 (`codes`, `accounts`, `weather`, `prices`, `api`). 테이블 이름은 `db_table`로 이 문서의 이름에 맞춘다.

**비어도 되는 컬럼 (NULL 허용).** 값이 없다는 것(NULL)과 0은 다르다. 이 컬럼을 읽는 코드는 `None`을 처리해야 한다.
| 테이블 | 컬럼 | 이유 |
|---|---|---|
| `item` | `hs_code`, `ncpms_crop_code`, `nongsaro_code` | 해당 기능을 만들 때 채운다 (1주차엔 `at_code`만 필요) |
| `market_closure` | `reason` | 직접 입력하며 사유를 모를 수 있다 |
| `weather_daily` | `avg_temp`, `max_temp`, `min_temp`, `rain_mm`, `humidity` | 관측값이 빠진 날이 있다. 빠진 값을 0으로 채우지 않는다 |
| `user_profile` | `lat`, `lng`, `transport_cost_per_km`, `storage_cost_per_week` | 운송비·보관비는 가입 뒤에 채운다. `lat`·`lng`는 서버가 시군구 중심 좌표로 채우고, 좌표 목록에 없는 시군구면 NULL (`sido`, `sigungu`는 가입 때 필수) |
| `forecast` | `last_week_price` | 기준 시점에 지난주 실제 가격이 없을 수 있다 |
| `collect_log` | `finished_at`, `error_msg` | 실행 중이거나 성공이면 없다 |

위에 적지 않은 컬럼은 모두 NOT NULL이다.

**삭제 규칙 (`on_delete`).** DB의 FK 제약이 아니라 Django가 처리한다 (2.2절 마지막 문단 참고).
| 규칙 | 해당 | 의미 |
|---|---|---|
| `PROTECT` | `settle_price`·`auction_trade`의 `market`, `item`, `crop_production.item`, `sale_record`의 `market`, `item`, `my_farm.item`, `forecast`의 `market`, `item`, `item_producing_area.station` | 가격 이력이 있는 시장·품목, 주산지가 쓰는 관측소는 지울 수 없다 |
| `CASCADE` | `user_interest_item`(`user`, `item`), `user_interest_market`(`user`, `market`), `user_profile.user`, `sale_record.user`, `my_farm.user`, `daily_brief.farm`, `daily_todo.brief`, `farm_log.farm`, `weekly_plan.farm`, `plan_item.plan`, `chat_session.user`, `chat_message.session`, `market_closure.market`, `market_route.market`, `item_producing_area.item`, `weather_daily.station` | 부모를 지우면 함께 지운다 |

**기본값.** `default`는 Django가 값을 채울 때만 적용되고 DB에는 기본값이 없다. SQL로 직접 INSERT하는 수집기는 값을 직접 넣어야 한다. DB에도 기본값을 심을지(`db_default`)는 수집기를 만들 때 정한다.
| 테이블 | 컬럼 | 기본값 |
|---|---|---|
| `market` | `is_collect`, `is_reference` | false |
| `item` | `is_storable`, `is_forecast` | false |
| `item` | `is_hidden` | false (DB에도 기본값이 있다, `db_default`) |
| `collect_log` | `row_count`, `api_calls` | 0 |
| `user_profile` | `loss_rate` | 0 |

**제약·인덱스 이름.**
| 이름 | 테이블 | 내용 |
|---|---|---|
| `idx_sale_user_date` | `sale_record` | (user_id, sale_date) |
| `uk_settle_price` | `settle_price` | UK① (trade_date, market_id, item_id, grade) |
| `uk_market_route` | `market_route` | (sido, sigungu, market_id) |
| `idx_settle_item_mkt_date` | `settle_price` | (item_id, market_id, trade_date) |
| `idx_auction_mkt_item_at` | `auction_trade` | (market_id, item_id, auction_at) |

---

## 3. 2주차 이후 테이블 (주요 컬럼)

| 테이블 | 주요 컬럼 | 키·비고 | 관련 REQ |
|---|---|---|---|
| `realtime_price` | trade_date(정산일자. 전날 오후 경매분 포함, settle_price와 같은 기준), market_id, item_id, avg_price(물량 가중, 원/kg), min_price, max_price, volume_kg, trade_count, last_auction_at(UTC), updated_at(UTC) | UK(trade_date, market_id, item_id) `uk_realtime_price`. Flink `realtime_price` 작업이 UPSERT (`source_key`로 중복 제거 후 집계). **구현됨** (`prices` 앱) | REQ-PRC-004 |
| `sale_record` | user_id, sale_date, market_id, item_id, grade, volume_kg, amount_won, created_at | grade 기본 `ALL`(settle_price.grade와 같은 값), amount_won은 총액(원). 평균 대비 %는 저장하지 않고 조회 때 settle_price(같은 날짜·시장·품목·등급)와 맞춰 계산. 인덱스 `idx_sale_user_date`(user_id, sale_date). **구현됨** (`accounts` 앱) | REQ-SAL-001~003 |
| `forecast` | item_id, market_id, base_week(예측 기준 월요일), horizon(1~4), target_week, pred_price, lower80, upper80, last_week_price, model_version, created_at | UK(item_id, market_id, base_week, horizon) `uk_forecast`. 지난 예측도 지우지 않음. h1의 target_week = base_week(이번 주), h4 = 3주 뒤. 값 채우기는 `ml/` 예측 작업(김기현). **구현됨** (`prices` 앱) | REQ-PRD-001~005 |
| `forecast_backtest` | item_id, market_id, target_week(대상 주 월요일), horizon(1~4), pred_price, lower80, upper80, model_version(예: `v4-backtest`), created_at | UK(item_id, market_id, target_week, horizon) `uk_forecast_backtest`. 검증 예측: 서비스 예측(`forecast`)이 없던 기간을 모델 검증(OOF·테스트) 때의 예측으로 채운다. 그 주 이전 데이터로만 학습한 값이지만 그때 실제로 보여 준 예측이 아니라서 `forecast`와 섞지 않는다. 값 채우기는 `ml/farmit_ml/backtest_store.py`(김기현). **구현됨** (`prices` 앱) | REQ-PRD-005 |
| `market_route` | sido, sigungu(출발지, user_profile과 같은 표기), market_id, distance_m(도로 거리 m), toll_won(통행료 원, 1종 차량·하이패스 아님), duration_s(소요 시간 초, 참고용), fetched_at(UTC) | UK(sido, sigungu, market_id) `uk_market_route`. 시군구 중심 → 시장의 카카오모빌리티 자동차 길찾기 결과를 저장해 다시 쓴다. 그 시군구 회원이 판매 추천을 처음 열 때 채운다(`prices/routes.py`). 시장 좌표를 고치면 그 시장 행을 지워 다시 받는다. market CASCADE. **구현됨** (`prices` 앱) | REQ-REC-002 |
| `special_event` | event_type(WARNING·IMPORT_SURGE·PEST_INCREASE·GOV_NOTICE), item_id(없으면 NULL), sido, sigungu(NULL이면 시도 전체), occurred_at, title, detail(JSON: 비교 수치 등), source_url, source_ref | 특수 상황 1건 = 1행. UK(event_type, source_ref) `uq_special_event_source`. 기상특보는 source_ref = `source_key:status`, 상태가 발표·변경발표일 때만 만든다. 수입량 급증은 `batch/spark/alert_rules.py`가 만들고 sido = `전국`, source_ref = `hs_code:YYYY-MM`, occurred_at = 그달 1일 00:00(한국)의 UTC. 예찰 증가도 같은 작업이 만들고 sido = 주산지 표기(회원 프로필과 같은 옛 시도 이름), source_ref = `item_id:sigungu_code:YYYY-MM-DD`(품목·시군·조사일 하나), occurred_at = 조사 기준일 00:00(한국)의 UTC, detail.pests = 기준을 넘은 항목 목록. **구현됨** (`alerts` 앱) | REQ-ALT-001, 004~006 |
| `alert` | user_id, special_event_id, created_at, read_at | 회원별 알림. read_at이 NULL이면 안 읽음. UK(user_id, special_event_id) `uq_alert_user_event`. 수입량 급증·예찰 증가 알림은 `batch/spark/alert_rules.py`가 최근 60일 사건만 INSERT IGNORE로 만든다 (수입량: 관심 품목 회원 모두, 예찰: 관심 품목 회원 중 프로필 시도·시군이 같은 회원). **구현됨** (`alerts` 앱) | REQ-ALT-003~005 |
| `crop_production` | item_id, year, area_ha(ha), production_kg(KOSIS 톤 × 1000), yield_kg_10a(10a당 kg), kosis_updated_on(KOSIS 최종 수정일 `LST_CHN_DE`) | UK(item_id, year) `uk_crop_production`. KOSIS 과실생산량(DT_1ET0292) **전국·연** 단위. item 이름과 정확히 같은 과일만 저장(`기타`처럼 item에 이름이 둘이면 제외). 값 3개는 KOSIS에 없을 수 있어 NULL 허용. 예측은 `kosis_updated_on` 뒤에만 그해 값을 쓴다(공표 전 값 누수 방지). `collectors/weather/kosis.py`가 UPSERT. **구현됨** (`prices` 앱) | REQ-COL-003 |
| `import_monthly` | item_id, hs_code(item.hs_code 그대로. 6자리면 아래 10자리 합), ym(그달 1일), import_kg(kg), import_usd(USD) | UK(hs_code, ym) `uk_import_monthly`. 관세청 나라별 행을 달마다 더함. 거래 없는 달도 0으로 저장(공표된 마지막 달까지). `collectors/imports/customs.py`가 UPSERT. **구현됨** (`alerts` 앱) | REQ-ALT-004, REQ-HIS-001 |
| `pest_survey` | ncpms_crop_code, insect_key(NCPMS 회차 키), survey_type(기본조사·노지고추 등), survey_year, survey_round, survey_date(조사 기준일), sido, sigungu, sigungu_code, pest_code(inqireCnClCode), pest_name, value(decimal 12,3) | 시군·항목 하나 = 1행. UK(insect_key, sigungu_code, pest_code) `uk_pest_survey`, 인덱스(ncpms_crop_code, survey_date). 회차 번호의 날짜가 해마다 달라 같은 시기 비교는 survey_date로 한다. 품목과는 `item.ncpms_crop_code`로 잇는다. `collectors/pests/ncpms.py`가 UPSERT. **구현됨** (`alerts` 앱) | REQ-ALT-005, REQ-HIS-001 |
| `past_case` | item_id, market_id, event_type(HEAT_WAVE·HEAVY_RAIN·COLD_WAVE·IMPORT_SURGE·PEST_INCREASE), sido, event_start, event_end(한국 날짜), base_week(사건 시작 주 월요일), base_price(그 주 kg당 가격, 등외·하·5등 이하 제외 물량가중, 원/kg), change_w1~w4(기준 주 대비 1~4주 뒤 변화율 %, 거래 없으면 NULL), normal_w1~w4(평년 같은 주 변화율 %: 사건이 난 해를 뺀 다른 해의 같은 주차 평균, 3년 미만이면 NULL. 계절 움직임과 나란히 보려고 둔다), detail(JSON: share 걸린 주산지 물량 비중 %, places 걸린 주산지 '시도 시군', normal_years 평년에 쓴 해 수), computed_at(UTC) | 사건 1건 × 시장 1곳 = 1행. UK(item_id, market_id, event_type, event_start) `uk_past_case`, 인덱스 `ix_past_case_item_type`(item_id, event_type, event_start). `batch/spark/past_case.py`가 매번 전부 다시 계산해 한 트랜잭션으로 통째로 바꾼다. 시장은 수집·참고 시장. **구현됨** (`alerts` 앱) | REQ-HIS-001 |
| `chat_session` | user_id, title(첫 질문 앞 40자), created_at, deleted_at(회원이 지운 시각 UTC, NULL = 지우지 않음, 2026-12-22 추가. 지우면 제목과 그 대화 메시지의 content·sources를 비우고, 하루 질문 수·토큰 집계용으로 행만 남긴다. 처음 지운 시각을 바꾸지 않는다) | 인덱스 `idx_chat_session_user`(user_id, created_at). user CASCADE. **구현됨** (`chat` 앱) | REQ-CHT-008 |
| `chat_message` | session_id, role(user·assistant), content, intent(판매·시세·병해충·날씨재해·재배·내농사·종합·범위밖, 사용자 메시지는 NULL. 내농사·종합은 2026-12-12 K67에서 추가), sources(JSON, 인용된 근거만), input_tokens, output_tokens(그 답변의 LLM 호출 합계), latency_ms(NULL 허용), created_at | 대화를 지우면 content·sources만 비우고 나머지 값은 남긴다. 하루 질문 수(role=user, 한국 시간 오늘) 제한과 비용·응답 시간 측정에 사용. 인덱스 `idx_chat_message_session`(session_id, created_at). session CASCADE. **구현됨** (`chat` 앱) | REQ-CHT-001~008, REQ-NFR-002, 008 |
| `farm_schedule` | item_id, task_name, stage(농사로 시기정보 구분, 예: 생육과정(주요농작업)), start_month, start_period(상·중·하), end_month, end_period | 농사로 농작업일정(farmWorkingPlanNew). 품목마다 **대표 일정 하나**(이름이 같음 > 보통 > 노지 > 촉성 > 반촉성)의 시기정보. 끝 월이 시작 월보다 작으면 해를 넘는다. 인덱스 `ix_farm_schedule_item`(item_id, start_month). item CASCADE. 품목 이름은 `rag/crop_names.json`으로 농사로 작물 이름에 맞춘다(item의 `nongsaro_code`는 쓰지 않음). `manage.py collect_farm_schedule`가 품목별로 행을 통째로 바꾼다. **구현됨** (`farming` 앱, 개발 DB 77개 품목·1,985행) | REQ-RAG-002, 003, 005, REQ-COL-006 |
| `weekly_farm_info` | content_no(농사로 글 번호 `cntntsNo`), title(예: 주간농사정보 제 47호 (2026.11.23~11.29.)), week_start, week_end(제목의 기간, 한국 날짜. 못 읽으면 NULL), registered_on(농사로 등록일), pdf_url(PDF 원문 주소), summary(JSON: PDF '요약' 쪽을 분야별로 자른 `[{"section": "과수", "items": ["(과원 정비) ..."]}]`, 못 읽으면 `[]`), collected_at(UTC) | 호 하나 = 1행. UK(content_no) `uk_weekly_farm_info`. 농사로 주간농사정보(weekFarmInfo)는 본문 없이 첨부(hwpx·pdf)만 줘서, PDF의 요약 쪽만 pypdf로 읽는다. 분야는 농업정보·벼·밭작물·채소·과수·화훼·특작·축산·양봉 순서로 고정. 품목별로 나뉘지 않는다. 작성자 실명(`writerNm`)과 본문(담당자 이름·전화가 있다)은 저장하지 않는다. `manage.py collect_weekly_farm_info`가 최근 호를 UPSERT (키는 `NONGSARO_WEEKFARM_KEY`). compose의 `weekly-farm-collector`가 하루 한 번 실행한다(실패하면 1시간 뒤 재시도). (`farming` 앱) | REQ-RAG-008, REQ-COL-006 |
| `my_farm` | user_id, item_id, stage(`PREPARE` 준비 중: 아직 심지 않음 · `GROWING` 재배 중 · `SELLING` 판매 중: 수확했거나 저장해 두고 팔 것이 있음), expected_volume_kg(예상 수확량 또는 팔 물량 kg, decimal 12,1, NULL 허용), created_at, updated_at(UTC) | 내 농사 1건 = 회원이 실제로 키우는 품목 하나. UK(user_id, item_id) `uk_my_farm`. 회원당 최대 5개(API가 막는다). 관심 품목(`user_interest_item`)은 가격을 보려는 품목이라 따로 둔다. stage 기본값 `GROWING`. user CASCADE, item PROTECT. **구현됨** (`agent` 앱) | REQ-AGT-001, 002 |
| `daily_brief` | farm_id, brief_date(한국 날짜), status(`OK` 에이전트가 만듦 · `FALLBACK` LLM 실패로 도구 결과만으로 만듦), summary(한 줄 요약. 새로 할 일이 없으면 그 안내 문장, varchar 300), trigger(`DAILY` 아침 배치(`brief-maker` 서비스, 새 가격 예측이 나와 다시 만든 것 포함) · `WARNING` 특보로 다시 만듦 · `MANUAL` 회원이 홈에서 처음 만듦), model, input_tokens, output_tokens, tool_calls(도구를 부른 횟수), created_at, updated_at(UTC) | 내 농사 1건의 하루치 "오늘 할 일" 묶음. UK(farm_id, brief_date) `uk_daily_brief`: 같은 날 다시 만들면 이 행을 고쳐 쓴다(멱등). 토큰·도구 호출 수는 비용 집계용(REQ-NFR-008). farm CASCADE | REQ-AGT-003, 005 |
| `daily_todo` | brief_id, position(보여 줄 순서, 1부터), title(할 일, varchar 100), reason(이유, varchar 500), sources(JSON 목록: `{title, source_label, url, source_type}`. 이 할 일이 나온 근거), done_at(체크한 시각 UTC. NULL = 안 끝냄. state가 `DONE`일 때만 값이 있다), state(`OPEN` 아직 · `DONE` 끝냄 · `SKIPPED` 건너뜀 · `POSTPONED` 회원이 내일로 미룸, 기본 `OPEN`), carried_from_id(넘어온 전날 할 일, NULL 허용, UNIQUE: 한 할 일은 한 번만 넘어간다), carry_count(넘어온 횟수, 0 = 오늘 새로 만든 일), plan_item_id(이 할 일이 나온 주간 계획 항목, NULL 허용 = 계획 없이 그날 만든 일. 있으면 권장 시기로 이월을 정한다, 2026-12-21 추가), ref(원본 자료 식별, varchar 100, 기본 ''. LLM 실패 때의 기본 할 일만 채운다: `alert:<special_event id>` 특보 대응 · `sale:<품목 id>:<예측 기준 주 YYYY-MM-DD>` · `sale:<품목 id>:settle:<정산일>` 판매 추천 · `schedule:<농작업 이름>` 농작업일정. 제목은 보여 주기용이라 같은 일인지 판단에 쓰지 않는다, 2026-12-21 추가), valid_until(원본 자료로 이 일을 할 수 있는 마지막 날, 한국 날짜, NULL 허용. 특보 = 발표일 + 6일, 판매 추천 = 마지막 대상 주의 일요일 또는 정산일 + 6일. 있으면 제목 날짜 대신 이 날짜로 이월을 정한다, 2026-12-21 추가), created_at(UTC) | 할 일 1건. 인덱스 `idx_daily_todo_ref`(ref). 하루 최대 5건. 근거가 없는 할 일은 저장하지 않는다. 같은 날 다시 만들 때 `state=OPEN`이고 `carry_count=0`인 행만 지우고 새로 만든다(체크·건너뜀·미룸·넘어온 행은 그대로). 이월 규칙은 REQ-AGT-010 (2026-12-21: state·carried_from_id·carry_count 추가, 이미 체크한 행은 마이그레이션에서 `DONE`으로 맞춤). brief CASCADE, carried_from SET_NULL, plan_item SET_NULL | REQ-AGT-003, 004, 010, 011 |
| `farm_log` | farm_id, log_date(한 날, 한국 날짜), task_key(작업 이름: 농작업일정의 작업 이름 → 작업 묶음(시비·전정 등) → `기타` 순으로 맞춘 값, varchar 50), text(할 일 제목, varchar 100), result(`DONE` 했음 · `SKIPPED` 건너뜀), source(`AUTO` 할 일 체크 · `USER` 회원이 직접 씀(화면 없음)), todo_id(이 기록을 만든 할 일, NULL 허용, UNIQUE), created_at(UTC) | 농사 일지 1건 (2026-12-21 추가). 할 일을 끝냄·건너뜀으로 바꾸면 남고, 되돌리면 지운다. 오늘 할 일 에이전트가 최근 14일치(오늘 포함)를 읽는다. LLM 없이 만든 기본 할 일·계획(FALLBACK)이 같은 일을 다시 넣지 않는 판단은 `daily_todo.ref`로 한다(task_key는 분류라 쓰지 않는다. ref가 없던 옛 기록만 이 표의 `text`로 맞춘다. 기준은 requirements.md REQ-AGT-010). 일지가 생기기 전(마이그레이션 0003 이전)에 체크한 할 일은 마이그레이션 0005가 done_at의 한국 날짜로 일지를 만들어 둔다(2026-12-21, task_key 규칙은 그 파일에 고정). 인덱스 `idx_farm_log_date`(farm_id, log_date). farm CASCADE, todo SET_NULL(할 일이 지워져도 기록은 남는다) | REQ-AGT-004, 010 |
| `weekly_plan` | farm_id, week_start(그 주 월요일, 한국 날짜), summary(이번 주 한 문장, varchar 300), status(`OK` 에이전트가 만듦 · `FALLBACK` LLM 실패로 농작업일정·지난주 못 끝낸 일로 만듦), model, input_tokens, output_tokens, tool_calls, created_at(UTC) | 내 농사 1건의 한 주 계획 (2026-12-21 추가). 그 주 첫 오늘 할 일을 만들 때 한 번 만든다(주 1회 LLM). UK(farm_id, week_start) `uk_weekly_plan`. 토큰·도구 호출 수는 비용 집계용(REQ-NFR-008). farm CASCADE | REQ-AGT-011 |
| `plan_item` | plan_id, position(1부터), task_key(작업 이름, `farm_log.task_key`와 같은 규칙, varchar 50), title(varchar 100), reason(varchar 500), window_start·window_end(권장 시기, 한국 날짜), sources(JSON 목록, `daily_todo.sources`와 같은 모양), state(`PLANNED` 할 예정 · `DONE` 끝냄 · `SKIPPED` 건너뜀 · `CARRIED` 권장 시기가 지나 다음 주로 넘김, 기본 `PLANNED`), carried_count(다음 주로 넘어온 횟수, 0 = 이번 주 처음 계획), ref(원본 자료, `daily_todo.ref`와 같은 값, 기본 ''. LLM 실패 때 농작업일정으로 만든 항목만 `schedule:<농작업 이름>`. 오늘 할 일로 옮길 때 그대로 넘겨 주간 계획과 오늘 할 일이 같은 농작업을 같은 일로 본다, 2026-12-21 추가) | 주간 계획 항목 1건 (2026-12-21 추가). 한 계획에 최대 7건. 근거가 없는 항목과 권장 시기가 계획한 날 ~ 그 주 일요일 밖인 항목은 저장하지 않는다(서버 검증). 할 일을 끝냄·건너뜀으로 바꾸면 이 행도 같은 값, 되돌리면 `PLANNED`. 다음 주 계획을 만들 때 아직 `PLANNED`인 지난 항목은 `CARRIED`로 바꾸고 새 계획 맨 앞에 복사한다(carried_count 2까지). plan CASCADE | REQ-AGT-011 |
| `community_post` | board(`FREE` 자유 · `SUGGEST` 건의사항), user_id, title(varchar 100), content(text, 최대 5,000자는 API가 막는다), status(건의사항 처리 상태 `RECEIVED` 접수 · `REVIEWING` 검토 중 · `DONE` 반영 · `HOLD` 보류, 자유 글은 NULL), answer(관리자 답변 text, NULL 허용), answered_at(UTC, NULL 허용), created_at, updated_at(UTC, 상태·답변 포함 마지막 변경), edited_at(글쓴이가 제목·본문을 실제로 바꾼 마지막 시각 UTC, NULL = 고친 적 없음, 2026-12-21 추가) | 커뮤니티 글 1건. 인덱스 `ix_community_post_board`(board, created_at). user CASCADE(탈퇴하면 글도 지운다, REQ-USR-004). 2026-12-21 추가. **구현됨** (`community` 앱) | REQ-COM-001, 002, 004 |
| `community_comment` | post_id, user_id, content(varchar 1000), created_at(UTC) | 댓글 1건. 인덱스 `ix_community_comment_post`(post_id, created_at). post CASCADE, user CASCADE. 2026-12-21 추가. **구현됨** (`community` 앱) | REQ-COM-003 |
| `price_alert` (선택) | user_id, item_id, market_id, target_price, is_active, notified_at | | REQ-ALT-007 |

---

## 4. Elasticsearch 인덱스 (MySQL 밖)

| 인덱스 | 내용 | 관련 REQ |
|---|---|---|
| `press_release` | news_id(정책브리핑 newsId, ES `_id`), title·summary(nori 분석, 요약은 목록의 앞 200자. K55: 낱말 일부 검색용 서브필드 `title.ngram`·`summary.ngram`은 글자 2개씩 자른 조각 — 매핑이 바뀌어 기존 인덱스는 `press_collect --recreate --since 날짜`로 한 번 다시 만든다), published_date(보도 날짜, 한국 날짜 그대로), source(농림축산식품부·농촌진흥청), url, license, collected_at(UTC). 본문·첨부는 저장하지 않는다. 벡터 없이 키워드 검색만. **구현됨** (Y10, `manage.py press_collect`) | REQ-SRC-002, REQ-COL-007, REQ-ALT-006 |
| `rag_docs` | 문서 조각 1개 = 1문서. chunk_id(`{doc_id}:{순번}`, ES `_id`), doc_id, chunk_no, source_type(`ncpms_pest`·`fieldtech`·`fieldqna`·`disaster`·`weekfarm`), source_label, title·text(nori 분석), crop_names(keyword, 작물 필터), pest_name, url, license, vector(dense_vector 384, cosine). **구현됨** (Y12: NCPMS 병해충·현장기술지원, Y11: 농작물재해예방정보 최근 24개월 정기 호. `disaster` 문서는 여러 작물을 함께 다뤄 `crop_names`가 비어 있고(공통 문서), 작물 필터는 고른 작물 + 공통 문서를 모두 찾는다. 농업기술길잡이 목차는 색인하지 않고 `data/rag/docs/guide.jsonl`에 두어 원문 링크에만 쓴다 — 공공누리 제4유형. K49: `fieldqna`는 농사로 현장애로기술사례(농가 질문 + 전문가 답변)로, 품목 분류가 없어 제목에서 찾은 작물 이름을 `crop_names`에 넣고 제목에 작물이 없는 글은 색인하지 않는다) | REQ-CHT-001~007, REQ-RAG-001 |
| `collect_log` | MySQL `collect_log`를 옮겨 Kibana에서 시각화. 컬럼은 MySQL과 같고 id(ES `_id`)·source·status는 keyword, target_date·started_at·finished_at(UTC)은 date, error_msg는 text. 이미 옮긴 최대 id 다음 행만 10분마다 옮긴다 (행이 바뀌지 않으므로). **구현됨** (K23, Airflow `collect_log_to_es`, 대시보드 `infra/kibana/collect_status.ndjson`) | REQ-COL-008 |

벡터 검색 저장소는 **ES 통합**으로 정했다 (2026-11-15, 결정 0011). 임베딩은 로컬 `intfloat/multilingual-e5-small`(384차원), 검색은 nori 키워드(BM25) + 벡터(kNN)를 RRF로 합친다. 색인: `python manage.py rag_collect` → `rag_index`. ES는 `infra/elasticsearch`(8.19.3 + analysis-nori) 컨테이너, 127.0.0.1:9200에만 열린다.

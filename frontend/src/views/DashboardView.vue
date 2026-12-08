<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { fetchAlerts, fetchCases } from '@/api/alerts'
import { fetchMonthlyTasks, fetchWeeklyFarmInfo } from '@/api/farming'
import http from '@/api/http'
import { fetchForecasts, fetchRealtimePrices } from '@/api/prices'
import BaseButton from '@/components/common/BaseButton.vue'
import ItemSelect from '@/components/common/ItemSelect.vue'
import InfoTip from '@/components/common/InfoTip.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import NowWeather from '@/components/home/NowWeather.vue'
import SellNowTrial from '@/components/recommend/SellNowTrial.vue'
import { useAlertStore } from '@/stores/alerts'
import { useAuthStore } from '@/stores/auth'
import { useCurrentItemStore } from '@/stores/currentItem'
import { BRIEFING_EMPTY_TEXT, buildBriefing, weeklyChange } from '@/utils/briefing'
import { addDays, formatKstDateTime, mondayOf, todayKst } from '@/utils/dates'
import { CASE_TYPES, alertTypeLabel, caseTypeLabel, formatPct, regionText } from '@/utils/alerts'
import { CHAT_MAX_LENGTH, chatAskRoute } from '@/utils/chat'
import { formatWon, priceChange, summarizeForecast, summarizeRealtime, summarizeMonthly } from '@/utils/dashboard'
import { summarizeWeeklyFarm, weeklyPeriodText } from '@/utils/farming'
import { realtimeState, realtimeStatusText } from '@/utils/realtime'

// SCR-003 대시보드 (docs/screens.md).
// ① 관심 품목 오늘 경매가: 고른 품목의 시장별 평균가와 마지막 수집 시각 (K33, REQ-PRC-004, GET /api/prices/realtime)
// ② 이번 주 예측: 고른 품목의 이번 주 예측가 상위 3개 시장·80% 구간·명절 주의 (K33, REQ-PRD-001·003, GET /api/forecasts)
// ③ 안 읽은 알림 3개 (K20, REQ-ALT-003, GET /api/alerts?unread=true&size=3)
// ④ 이번 달 할 일: 고른 품목의 이번 달 시작·계속 농작업과 주의 시기 (K33, REQ-RAG-002, GET /api/farming/monthly)
// ④-2 이번 주 농사 정보: 농촌진흥청 주간농사정보에서 고른 품목 분야의 요약 (K48, REQ-RAG-008, GET /api/farming/weekly)
// ⑤ 특수 상황 과거 사례 요약: 고른 품목의 사건 종류별 건수와 4주 뒤 평균 변화 (K20, REQ-HIS-001·002, GET /api/cases)
// ⑥ 채팅 입력창: 입력 후 /chat?q=로 이동, 채팅 화면이 질문 칸을 채운다 (K33, REQ-CHT-001)
// 맨 위 오늘의 한 줄 브리핑: 시세 변화·안 읽은 알림·이번 달 할 일을 한 문장으로 (K45, GET /api/markets, GET /api/prices/daily unit=week)
// 비회원(K43, 공개 홈): 같은 화면을 기본 품목으로 보여 준다. 회원 전용인 ③ 알림과 ⑥ 채팅 자리는 가입 안내로 바꾼다.
const auth = useAuthStore()
const currentItem = useCurrentItemStore()
const alertStore = useAlertStore()

const alerts = ref([])
const alertsTotal = ref(0)
const alertsLoading = ref(true)
const alertsError = ref(false)

// 로그인 여부를 알기 전에는 아무것도 그리지 않는다 (새로고침한 회원에게 비회원 화면이 잠깐 보이지 않게)
const ready = ref(false)
const isGuest = computed(() => !auth.isLoggedIn)

// 홈에서 볼 품목. 머리말의 품목 선택 상자(검색·★ 관심 품목)에서 바꾼다.
// 처음 품목은 '지금 보는 품목' 규칙: 다른 화면에서 고른 품목 → 관심 품목(앞에서부터) → 가격 예측 대상 → 첫 품목
const items = ref([])
const itemId = ref(null)
const item = computed(() => items.value.find((it) => it.item_id === itemId.value) ?? null)
const hasInterest = computed(() => (auth.user?.interest_items ?? []).length > 0)

async function loadItems() {
  try {
    items.value = (await http.get('/items')).data.data
    itemId.value = currentItem.initial(items.value)
  } catch {
    // 5xx·네트워크 오류 토스트는 인터셉터가 띄운다. 품목이 없으면 카드가 안내 문구를 보여 준다
  }
}

const noItemText = '품목 목록을 불러오지 못했습니다. 새로고침해 주세요.'
const caseMeta = ref(null)
const casesLoading = ref(false)
const casesError = ref(false)

async function loadAlerts() {
  alertsLoading.value = true
  alertsError.value = false
  try {
    const res = await fetchAlerts({ unread: true, size: 3 })
    alerts.value = res.data
    alertsTotal.value = res.meta.total
    alertStore.unreadCount = res.meta.total // 상단 아이콘 숫자도 같은 값으로
  } catch {
    alertsError.value = true // 401은 인터셉터가 로그인 화면으로, 5xx는 토스트
  } finally {
    alertsLoading.value = false
  }
}

async function loadCases() {
  if (!item.value) return
  casesLoading.value = true
  casesError.value = false
  try {
    caseMeta.value = (await fetchCases({ itemId: item.value.item_id })).meta
  } catch {
    casesError.value = true
  } finally {
    casesLoading.value = false
  }
}

// 오늘 경매가. 503 DATA_NOT_READY(오늘 수집 전)는 오류가 아니라 안내로 보여 준다 (PriceRealtimeCard와 같은 방식)
const realtimeRows = ref([])
const collectedAt = ref(null)
const realtimeLoading = ref(false)
const realtimeNotReady = ref('')
const realtimeError = ref(false)

async function loadRealtime() {
  if (!item.value) return
  realtimeLoading.value = true
  realtimeNotReady.value = ''
  realtimeError.value = false
  try {
    const res = await fetchRealtimePrices(item.value.item_id)
    realtimeRows.value = res.data
    collectedAt.value = res.meta.collected_at
  } catch (e) {
    realtimeRows.value = []
    if (e.apiError?.code === 'DATA_NOT_READY') realtimeNotReady.value = e.apiError.message
    else realtimeError.value = true
  } finally {
    realtimeLoading.value = false
  }
}

// 이번 달 할 일. 월은 서버가 한국 시간 오늘로 정한다 (month 생략)
const monthly = ref(null) // { data, meta }
const monthlyLoading = ref(false)
const monthlyError = ref(false)

async function loadMonthly() {
  if (!item.value) return
  monthlyLoading.value = true
  monthlyError.value = false
  try {
    monthly.value = await fetchMonthlyTasks(item.value.item_id)
  } catch {
    monthlyError.value = true
  } finally {
    monthlyLoading.value = false
  }
}

const monthlySummary = computed(() => summarizeMonthly(monthly.value?.data))

// 이번 주 농사 정보. 품목별 자료가 아니라서 품목이 없어도 보여 준다 (품목이 있으면 그 분야를 먼저)
const farmWeek = ref(null) // { data, meta }
const farmWeekLoading = ref(false)
const farmWeekError = ref(false)

async function loadFarmWeek() {
  farmWeekLoading.value = true
  farmWeekError.value = false
  try {
    farmWeek.value = await fetchWeeklyFarmInfo(item.value?.item_id)
  } catch {
    farmWeekError.value = true
  } finally {
    farmWeekLoading.value = false
  }
}

const farmWeekSummary = computed(() => summarizeWeeklyFarm(farmWeek.value?.data))
const farmWeekPeriod = computed(() => weeklyPeriodText(farmWeek.value?.data?.week_start, farmWeek.value?.data?.week_end))

// 채팅 입력창. Enter = 질문하기, Shift+Enter = 줄바꿈 (채팅 화면과 같은 동작)
const router = useRouter()
const chatText = ref('')
const chatRemaining = computed(() => auth.user?.chat_remaining_today ?? null)

function goChat() {
  const to = chatAskRoute(chatText.value)
  if (to) router.push(to)
}

function onChatKeydown(e) {
  // 한글 조합 중(isComposing) Enter는 글자 확정이라 이동하지 않는다 (ChatView onKeydown과 같은 규칙)
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    goChat()
  }
}

// 이번 주 예측. 503 DATA_NOT_READY(예측 대상인데 아직 예측 행이 없음)는 안내로
const forecast = ref(null) // { data, meta }
const forecastLoading = ref(false)
const forecastNotReady = ref('')
const forecastError = ref(false)

async function loadForecast() {
  if (!item.value) return
  forecastLoading.value = true
  forecastNotReady.value = ''
  forecastError.value = false
  try {
    forecast.value = await fetchForecasts(item.value.item_id)
  } catch (e) {
    forecast.value = null
    if (e.apiError?.code === 'DATA_NOT_READY') forecastNotReady.value = e.apiError.message
    else forecastError.value = true
  } finally {
    forecastLoading.value = false
  }
}

const forecastSummary = computed(() => summarizeForecast(forecast.value?.data))

// 오늘의 한 줄 브리핑 (K45). 시세는 기준 시장(market.is_reference, 가격 화면과 같은 규칙)의 주간 확정 평균가로 비교한다
const refMarket = ref(null)
const collectMarkets = ref([]) // 수집 대상 시장 목록 (오늘 경매가 카드가 내 시도의 시장을 고를 때도 쓴다)
const weekly = ref(null)
const weeklyLoading = ref(false)

async function loadWeekly() {
  if (!item.value) return
  weeklyLoading.value = true
  weekly.value = null
  try {
    if (!refMarket.value) {
      const markets = (await http.get('/markets')).data.data
      collectMarkets.value = markets
      refMarket.value = markets.find((m) => m.is_reference) ?? markets[0] ?? null
    }
    if (refMarket.value) {
      // 지지난주 월요일부터 어제까지: 월요일(이번 주 정산 없음)에도 비교할 두 주가 들어온다
      const params = {
        item_id: item.value.item_id,
        market_id: refMarket.value.market_id,
        unit: 'week',
        from: addDays(mondayOf(todayKst()), -14),
      }
      weekly.value = (await http.get('/prices/daily', { params })).data.data
    }
  } catch {
    // 실패하면 브리핑에서 시세 조각만 빠진다 (5xx 토스트는 인터셉터가 띄운다)
  } finally {
    weeklyLoading.value = false
  }
}

// 조각에 쓰는 데이터가 다 올 때까지 기다렸다가 한 번에 보여 준다 (문장이 중간에 바뀌지 않게)
const briefingLoading = computed(
  () => weeklyLoading.value || monthlyLoading.value || (!isGuest.value && alertsLoading.value),
)
const briefing = computed(() =>
  buildBriefing({
    item: item.value,
    market: refMarket.value,
    weekly: weekly.value,
    today: todayKst(),
    unreadAlerts: isGuest.value || alertsError.value ? null : alertsTotal.value,
    monthly: monthly.value?.data,
  }),
)

function loadItemCards() {
  loadWeekly()
  loadRealtime()
  loadForecast()
  loadMonthly()
  loadFarmWeek()
  loadCases()
}

onMounted(async () => {
  await auth.init() // 이 화면은 비회원도 들어오므로 가드가 기다려 주지 않는다
  await loadItems()
  ready.value = true
  loadItemCards()
  if (!isGuest.value) loadAlerts() // 알림은 회원 전용 API
})

// 품목을 바꾸면 다른 화면에서도 그 품목이 이어지게 기억하고 카드를 다시 불러온다
watch(itemId, (id, old) => {
  if (old == null) return // 처음 정해질 때는 onMounted가 불러온다
  currentItem.set(id)
  loadItemCards()
})

// 종류 순서는 화면 공통(CASE_TYPES)을 따르고, 사례가 있는 종류만
const caseRows = computed(() =>
  CASE_TYPES.map((t) => caseMeta.value?.summary?.find((s) => s.event_type === t.value)).filter(Boolean),
)
// 머리말 날짜. "11월 18일 수요일"처럼 한국 시간 기준
const todayLabel = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul',
  month: 'long',
  day: 'numeric',
  weekday: 'long',
}).format(new Date())

// 오늘 경매가 카드: 한 시장을 크게, 다음 3곳을 작은 칸으로. 나머지는 가격 화면에서 본다.
// 크게 보여 줄 시장은 회원의 관심 시장(★) → 회원과 같은 시도의 시장 → 거래량 1위 (비회원은 거래량 1위)
const realtime = computed(() =>
  summarizeRealtime(realtimeRows.value, 4, {
    interestMarketIds: (auth.user?.interest_markets ?? []).map((m) => m.market_id),
    localMarketIds: auth.user?.sido
      ? collectMarkets.value.filter((m) => m.sido === auth.user.sido).map((m) => m.market_id)
      : [],
  }),
)
const LEAD_REASON = { interest: '내 관심 시장', local: '내 지역 시장', volume: '거래량 1위' }
const leadRow = computed(() => realtime.value.rows[0] ?? null)
const otherRows = computed(() => realtime.value.rows.slice(1))
// 거래가 있는 시장 수 (카드에 보인 곳 + 못 넣은 곳). "N곳 모두 보기" 링크에 쓴다
const tradedCount = computed(() => realtime.value.rows.length + realtime.value.hidden)
// 경매 중인 시장이 하나라도 있을 때만 나머지 칸을 흐리게 한다 (오후에 모두 끝났으면 전부 흐려지지 않게)
const anyActive = computed(() => realtime.value.rows.some((r) => realtimeState(r) === 'active'))
const formatKg = (v) => `${Math.round(v ?? 0).toLocaleString('ko-KR')}kg`

// 변화율 색. 오르면 빨강, 내리면 파랑 (국내 가격 표시 관례)
const trendClass = (v) => (v == null || Number(v) === 0 ? '' : Number(v) > 0 ? 'up' : 'down')

// 직전 거래일 확정가 대비 등락 문구. 견줄 값이 없으면 null
function changeOf(row) {
  const c = priceChange(row)
  if (!c) return null
  const diff = Math.round(c.diff)
  const pct = `${c.pct > 0 ? '+' : ''}${c.pct.toFixed(1)}%`
  const arrow = diff > 0 ? '▲' : diff < 0 ? '▼' : ''
  return {
    cls: trendClass(diff),
    text: arrow ? `${arrow} ${Math.abs(diff).toLocaleString('ko-KR')}원 (${pct})` : '변동 없음',
    short: arrow ? `${arrow} ${pct}` : '변동 없음',
    date: `${Number(row.prev_trade_date.slice(5, 7))}/${Number(row.prev_trade_date.slice(8, 10))}`,
  }
}
const leadChange = computed(() => (leadRow.value ? changeOf(leadRow.value) : null))

// 숫자 줄 ①: 보여 줄 경매가가 있을 때만 (불러오는 중·수집 전·오류면 타일이 안내 문구를 보여 준다)
const showLead = computed(
  () => !!item.value && !realtimeLoading.value && !realtimeNotReady.value && !realtimeError.value && !!leadRow.value,
)

// 숫자 줄 ②: 이번 주 예측가가 가장 높은 시장. 없으면 타일이 이유를 한 줄로 보여 준다
const forecastLead = computed(() =>
  !forecastLoading.value && forecast.value?.meta.forecast_available ? (forecastSummary.value.top[0] ?? null) : null,
)
const forecastTileText = computed(() => {
  if (!item.value) return noItemText
  if (forecastNotReady.value) return forecastNotReady.value
  if (forecastError.value) return '가격 예측을 불러오지 못했습니다.'
  if (forecast.value && !forecast.value.meta.forecast_available) {
    return forecast.value.meta.message || `${item.value.name}은(는) 아직 가격 예측을 제공하지 않습니다.`
  }
  return '이번 주 예측이 없습니다.'
})

// 숫자 줄 ③: 기준 시장의 주간 확정 평균가와 앞 주 대비 변화 (브리핑의 시세 조각과 같은 계산)
const weekTile = computed(() => {
  const change = weeklyLoading.value ? null : weeklyChange(weekly.value, todayKst())
  if (!change) return null
  const latest = weekly.value
    .filter((r) => r.avg_price != null)
    .sort((a, b) => a.period.localeCompare(b.period))
    .at(-1)
  return {
    price: latest.avg_price,
    pct: change.pct,
    label: change.latestIsThisWeek ? '이번 주 평균가' : '지난주 평균가',
    base: change.latestIsThisWeek ? '지난주' : '그 전주',
  }
})

// 바로 하기: 회원은 회원 전용 화면으로, 비회원은 가입 없이 볼 수 있는 화면과 가입으로
const quickActions = computed(() => {
  const query = item.value ? { item_id: item.value.item_id } : {}
  if (isGuest.value) {
    return [
      { label: '가격 통계 보기', hint: '시장별 가격 흐름', to: { name: 'prices', query } },
      { label: '재배 정보 보기', hint: '이번 달 할 일과 작업 일정', to: { name: 'farming', query } },
      { label: '무료로 가입하기', hint: '판매 추천·알림·AI 상담', to: { name: 'signup' } },
    ]
  }
  return [
    { label: '판매 추천 보기', hint: '언제, 어디에 팔지', to: { name: 'recommend', query } },
    { label: '판매 기록 남기기', hint: '받은 가격을 시장 평균과 비교', to: { name: 'sales' } },
    { label: '증상 진단하기', hint: '사진·증상으로 병해충 찾기', to: { name: 'diagnose' } },
  ]
})
</script>

<template>
  <LoadingSpinner v-if="!ready" label="불러오는 중…" />
  <section v-else class="dashboard">
    <!-- 머리말: 화면 제목 + 오늘의 한 줄 브리핑 (K45, 조각을 누르면 해당 화면으로 간다) -->
    <header class="page-head">
      <div class="head-main">
        <h1 class="page-title">오늘 한눈에 보기</h1>
        <p class="briefing" aria-live="polite">
          <span class="muted">{{ todayLabel }}</span>
          <span class="sr-only">오늘의 브리핑</span>
          <span v-if="briefingLoading">오늘 상황을 정리하는 중…</span>
          <span v-else-if="!briefing.length">{{ BRIEFING_EMPTY_TEXT }}</span>
          <span v-else>
            <template v-for="(p, i) in briefing" :key="p.key">
              <RouterLink :to="p.to">{{ p.text }}</RouterLink>{{ i < briefing.length - 1 ? ', ' : '.' }}
            </template>
          </span>
        </p>
      </div>
      <div class="head-side">
        <label v-if="items.length" class="item-select">
          품목
          <ItemSelect v-model="itemId" :items="items" />
        </label>
        <!-- 내 위치의 현재 날씨(회원)와 현재 시각 (REQ-HOM-002) -->
        <NowWeather :member="!isGuest" />
      </div>
    </header>

    <!-- 비회원: 가입하면 무엇이 더 되는지 한 번만 안내한다 (채팅 입력창 자리) -->
    <div v-if="isGuest" class="onboarding">
      <div>
        <p class="onboarding-title">가입 없이 둘러보는 중입니다</p>
        <p class="muted">
          가입하면 내 품목·내 지역 기준으로 보여 드리고, 운송비를 반영한 판매 추천(길게는 4주 앞까지), 날씨·사건 알림, AI 상담을 쓸 수
          있습니다. <RouterLink :to="{ name: 'landing' }">서비스 소개</RouterLink>
        </p>
      </div>
      <BaseButton :to="{ name: 'signup' }" variant="primary">무료로 시작하기</BaseButton>
    </div>

    <!-- 관심 품목이 없는 회원: 등록을 한 번만 안내한다 (카드는 기본 품목으로 보여 준다) -->
    <div v-else-if="!hasInterest" class="onboarding">
      <div>
        <p class="onboarding-title">관심 품목을 등록해 보세요</p>
        <p class="muted">등록하면 홈이 내 품목으로 열리고 그 품목의 알림을 받습니다. 위 품목 상자의 ★로도 넣을 수 있어요.</p>
      </div>
      <BaseButton :to="{ name: 'mypage' }" variant="primary">관심 품목 등록</BaseButton>
    </div>

    <!-- 핵심 숫자 줄: 오늘 경매가 · 이번 주 예측 · 주간 평균가를 한 패널에 나란히 (자세한 내용은 아래 카드와 각 화면) -->
    <section class="panel prices">
      <header class="panel-head">
        <h2 class="panel-title">{{ item ? `${item.name} 가격` : '가격' }}</h2>
        <RouterLink v-if="item" :to="{ name: 'prices', query: { item_id: item.item_id } }" class="more-link">
          {{ showLead && realtime.hidden ? `거래 시장 ${tradedCount}곳 모두 보기 ›` : '가격 보기 ›' }}
        </RouterLink>
      </header>
      <div class="stat-row">
        <!-- ① 오늘 경매가: 대표 시장 한 곳 (관심 시장 → 내 지역 → 거래량 1위) -->
        <div class="card tile">
          <template v-if="showLead">
            <p class="stat-label">
              오늘 경매가 · {{ leadRow.market_name }}
              <span class="badge">{{ LEAD_REASON[realtime.leadReason] }}</span>
              <span class="status" :class="realtimeState(leadRow)">{{ realtimeStatusText(leadRow) }}</span>
            </p>
            <p class="tile-value">
              <span class="stat-value">{{ formatWon(leadRow.avg_price) }}<span class="stat-unit">/kg</span></span>
              <span v-if="leadChange" class="badge" :class="leadChange.cls">{{ leadChange.text }}</span>
            </p>
            <p v-if="leadChange" class="stat-meta">직전 거래일({{ leadChange.date }}) 확정가 대비</p>
            <!-- 평균만으로는 알 수 없는 가격 폭과 거래 규모 -->
            <p class="stat-meta">
              <template v-if="leadRow.min_price != null && leadRow.max_price != null">
                최저 {{ formatWon(leadRow.min_price) }} ~ 최고 {{ formatWon(leadRow.max_price) }} ·
              </template>
              {{ formatKg(leadRow.volume_kg) }} · {{ leadRow.trade_count }}건 거래
            </p>
            <p class="stat-meta">
              확정 전<InfoTip term="confirmed" />
              <template v-if="collectedAt"> · 마지막 수집 {{ formatKstDateTime(collectedAt) }}</template>
            </p>
          </template>
          <template v-else>
            <p class="stat-label">오늘 경매가</p>
            <p v-if="!item" class="stat-meta">{{ noItemText }}</p>
            <LoadingSpinner v-else-if="realtimeLoading" size="sm" label="오늘 경매가를 불러오는 중…" />
            <p v-else-if="realtimeNotReady" class="stat-meta">
              {{ realtimeNotReady }} 경매는 보통 새벽부터 오전 11시쯤까지 열립니다.
            </p>
            <div v-else-if="realtimeError" class="state">
              <p class="error">오늘 경매가를 불러오지 못했습니다.</p>
              <BaseButton @click="loadRealtime">다시 시도</BaseButton>
            </div>
            <p v-else class="stat-meta">오늘 경매가가 없습니다.</p>
          </template>
        </div>

        <!-- 이번 주 예측: 예측가가 가장 높은 시장 한 곳 (순위는 아래 카드) -->
        <div class="card tile">
          <p class="stat-label">
            이번 주 예측<template v-if="forecastLead"> · {{ forecastLead.market_name }}</template>
          </p>
          <template v-if="forecastLead">
            <p class="tile-value">
              <span class="stat-value">{{ formatWon(forecastLead.pred_price) }}<span class="stat-unit">/kg</span></span>
              <span class="badge" :class="trendClass(forecastLead.change_pct)">{{ formatPct(forecastLead.change_pct) }}</span>
            </p>
            <p class="stat-meta">지난주 대비 · 예측가가 가장 높은 시장</p>
            <p class="stat-meta">
              예상 범위 {{ formatWon(forecastLead.lower80) }}~{{ formatWon(forecastLead.upper80) }}<InfoTip term="range80" />
            </p>
          </template>
          <LoadingSpinner v-else-if="forecastLoading" size="sm" label="가격 예측을 불러오는 중…" />
          <p v-else class="stat-meta">{{ forecastTileText }}</p>
        </div>

        <!-- 주간 평균가: 기준 시장의 확정 평균가와 앞 주 대비 변화 (브리핑과 같은 값) -->
        <div class="card tile">
          <p class="stat-label">
            {{ weekTile ? weekTile.label : '주간 평균가' }}<template v-if="refMarket"> · {{ refMarket.name }}</template>
          </p>
          <template v-if="weekTile">
            <p class="tile-value">
              <span class="stat-value">{{ formatWon(weekTile.price) }}<span class="stat-unit">/kg</span></span>
              <span class="badge" :class="trendClass(weekTile.pct)">{{ formatPct(weekTile.pct) }}</span>
            </p>
            <p class="stat-meta">{{ weekTile.base }} 대비 · 확정 가격<InfoTip term="confirmed" /></p>
          </template>
          <LoadingSpinner v-else-if="weeklyLoading" size="sm" label="주간 가격을 불러오는 중…" />
          <p v-else class="stat-meta">견줄 주간 확정 가격이 아직 없습니다.</p>
        </div>
      </div>

      <!-- 오늘 경매가의 다른 시장 (거래량 순) -->
      <template v-if="showLead && otherRows.length">
        <ul class="market-grid">
          <li
            v-for="r in otherRows"
            :key="r.market_id"
            class="card"
            :class="{ dim: anyActive && realtimeState(r) !== 'active' }"
          >
            <span class="stat-label">{{ r.market_name }}</span>
            <span class="tile-price">
              {{ formatWon(r.avg_price) }}
              <span v-if="changeOf(r)" class="badge" :class="changeOf(r).cls">{{ changeOf(r).short }}</span>
            </span>
            <span class="status" :class="realtimeState(r)">{{ realtimeStatusText(r) }}</span>
          </li>
        </ul>
        <p class="panel-note">
          {{ realtime.hidden ? `오늘 경매가는 거래량이 많은 시장 ${realtime.rows.length}곳의 평균가(원/kg)입니다.` : '오늘 경매가는 시장별 평균가(원/kg)입니다.' }}
        </p>
      </template>
    </section>

    <div class="grid">
      <!-- ③ 안 읽은 알림 (비회원: 가입 안내) -->
      <article v-if="isGuest" class="card">
        <header class="card-head">
          <h2 class="card-title">날씨·사건 알림</h2>
        </header>
        <div class="state">
          <p class="muted">
            내 지역 기상특보, 수입량 급증, 병해충 증가를 알려 드립니다. 지역과 품목을 알아야 해서 가입한 뒤에 받을 수
            있습니다.
          </p>
          <BaseButton :to="{ name: 'signup' }">가입하고 알림 받기</BaseButton>
        </div>
      </article>
      <article v-else class="card">
        <header class="card-head">
          <h2 class="card-title">
            안 읽은 알림
            <span v-if="alertsTotal" class="count">{{ alertsTotal }}</span>
          </h2>
          <RouterLink :to="{ name: 'alerts' }" class="more-link">전체 보기 ›</RouterLink>
        </header>
        <LoadingSpinner v-if="alertsLoading" size="sm" label="알림을 불러오는 중…" />
        <div v-else-if="alertsError" class="state">
          <p class="error">알림을 불러오지 못했습니다.</p>
          <BaseButton @click="loadAlerts">다시 시도</BaseButton>
        </div>
        <p v-else-if="!alerts.length" class="state muted">안 읽은 알림이 없습니다.</p>
        <ul v-else class="alerts">
          <li v-for="a in alerts" :key="a.id">
            <RouterLink :to="{ name: 'alert-detail', params: { id: a.id } }" class="alert">
              <span class="meta">
                <span class="badge" :class="{ 'badge--danger': a.event_type === 'WARNING' }">{{ alertTypeLabel(a.event_type) }}</span>
                {{ regionText(a) }} · {{ formatKstDateTime(a.occurred_at) }}
              </span>
              <span class="title">{{ a.title }}</span>
            </RouterLink>
          </li>
        </ul>
      </article>

      <!-- ④ 이번 달 할 일 -->
      <article class="card">
        <header class="card-head">
          <h2 class="card-title">{{ monthly?.data?.month ? `${monthly.data.month}월` : '이번 달' }} 할 일</h2>
          <RouterLink v-if="item" :to="{ name: 'farming', query: { item_id: item.item_id } }" class="more-link">
            재배 정보 ›
          </RouterLink>
        </header>
        <p v-if="!item" class="state muted">{{ noItemText }}</p>
        <LoadingSpinner v-else-if="monthlyLoading" size="sm" label="이번 달 할 일을 불러오는 중…" />
        <div v-else-if="monthlyError" class="state">
          <p class="error">이번 달 할 일을 불러오지 못했습니다.</p>
          <BaseButton @click="loadMonthly">다시 시도</BaseButton>
        </div>
        <p v-else-if="monthly && !monthly.data.available" class="state muted">
          {{ monthly.meta.message || `${item.name}은(는) 농작업 일정이 없습니다.` }}
        </p>
        <template v-else-if="monthly">
          <p v-if="!monthlySummary.tasks.length" class="state muted">이번 달에 새로 하거나 이어 할 농작업이 없습니다.</p>
          <ul v-else class="tasks">
            <li v-for="t in monthlySummary.tasks" :key="`${t.tag}-${t.task}`">
              <span class="badge" :class="{ 'badge--primary': t.tag === '시작' }">{{ t.tag }}</span>
              <span class="task">{{ t.task }}</span>
              <span class="period">{{ t.period }}</span>
            </li>
          </ul>
          <p v-if="monthlySummary.hidden" class="more-count muted">외 {{ monthlySummary.hidden }}개</p>
          <p v-for="c in monthlySummary.cautions" :key="c.task" class="callout callout--danger">
            주의: {{ c.task }} ({{ c.period }})
          </p>
          <p class="footnote">출처: {{ monthly.meta.source }}</p>
        </template>
      </article>

      <!-- 바로 하기: 자주 가는 화면으로 한 번에 + ⑥ 채팅 입력창 (회원) -->
      <article class="card">
        <header class="card-head">
          <h2 class="card-title">바로 하기</h2>
        </header>
        <ul class="actions">
          <li v-for="a in quickActions" :key="a.label">
            <RouterLink :to="a.to" class="action">
              <span class="action-label">{{ a.label }}</span>
              <span class="action-hint">{{ a.hint }}</span>
              <span class="action-arrow" aria-hidden="true">›</span>
            </RouterLink>
          </li>
        </ul>
        <!-- ⑥ 채팅 입력창: 보내면 채팅 화면으로 가서 질문 칸을 채운다 (실제 전송은 채팅 화면에서) -->
        <form v-if="!isGuest" class="ask" @submit.prevent="goChat">
          <label for="dashboard-chat" class="ask-label">AI 농사 도우미에게 물어보기</label>
          <div class="ask-row">
            <textarea
              id="dashboard-chat"
              v-model="chatText"
              rows="1"
              :maxlength="CHAT_MAX_LENGTH"
              placeholder="예: 사과 잎에 갈색 반점이 생겼어요"
              @keydown="onChatKeydown"
            ></textarea>
            <BaseButton type="submit" variant="primary" :disabled="!chatText.trim()">질문하기</BaseButton>
          </div>
          <p class="ask-meta">
            <RouterLink :to="{ name: 'chat' }">채팅 열기</RouterLink>
            <template v-if="chatRemaining != null"> · 오늘 남은 질문 {{ chatRemaining }}회</template>
          </p>
        </form>
      </article>

      <!-- ② 이번 주 예측 (K13): 이번 주 예측가가 높은 시장 3곳 -->
      <article class="card">
        <header class="card-head">
          <h2 class="card-title">이번 주 예측</h2>
          <RouterLink v-if="item && !isGuest" :to="{ name: 'recommend', query: { item_id: item.item_id } }" class="more-link">
            판매 추천 ›
          </RouterLink>
        </header>
        <p v-if="!item" class="state muted">{{ noItemText }}</p>
        <LoadingSpinner v-else-if="forecastLoading" size="sm" label="가격 예측을 불러오는 중…" />
        <p v-else-if="forecastNotReady" class="state muted">{{ forecastNotReady }}</p>
        <div v-else-if="forecastError" class="state">
          <p class="error">가격 예측을 불러오지 못했습니다.</p>
          <BaseButton @click="loadForecast">다시 시도</BaseButton>
        </div>
        <p v-else-if="forecast && !forecast.meta.forecast_available" class="state muted">
          {{ forecast.meta.message || `${item.name}은(는) 아직 가격 예측을 제공하지 않습니다.` }}
        </p>
        <p v-else-if="forecast && !forecastSummary.top.length" class="state muted">이번 주 예측이 없습니다.</p>
        <template v-else-if="forecast">
          <p class="sub muted">
            예측가가 높은 시장 (전체 {{ forecastSummary.marketCount }}곳)<InfoTip term="range80" />
          </p>
          <ol class="rank">
            <li v-for="(r, i) in forecastSummary.top" :key="r.market_id">
              <span class="rank-no">{{ i + 1 }}</span>
              <span class="market">{{ r.market_name }}</span>
              <span class="num price">{{ formatWon(r.pred_price) }}</span>
              <span class="range">예상 범위 {{ formatWon(r.lower80) }}~{{ formatWon(r.upper80) }}</span>
              <span class="num change" :class="trendClass(r.change_pct)">{{ formatPct(r.change_pct) }}</span>
            </li>
          </ol>
          <p v-if="forecastSummary.holidayNotice" class="callout callout--danger">{{ forecastSummary.holidayNotice }}</p>
          <p v-if="forecast.meta.is_stale" class="callout callout--danger">이번 주 예측이 아직 갱신되지 않아 지난 예측을 보여 드립니다.</p>
          <p class="footnote">
            원/kg, {{ forecast.meta.base_week }} 주 예측, 변화율은 지난주 대비. 예측은 참고용이며 실제 가격과 다를 수
            있습니다.
          </p>
        </template>
      </article>

      <!-- ④-2 이번 주 농사 정보 -->
      <article class="card">
        <header class="card-head">
          <h2 class="card-title">이번 주 농사 정보</h2>
          <RouterLink :to="{ name: 'farming', query: { item_id: item?.item_id, tab: 'weekly' } }" class="more-link">
            전체 보기 ›
          </RouterLink>
        </header>
        <LoadingSpinner v-if="farmWeekLoading" size="sm" label="이번 주 농사 정보를 불러오는 중…" />
        <div v-else-if="farmWeekError" class="state">
          <p class="error">이번 주 농사 정보를 불러오지 못했습니다.</p>
          <BaseButton @click="loadFarmWeek">다시 시도</BaseButton>
        </div>
        <p v-else-if="farmWeek && !farmWeek.data.available" class="state muted">
          {{ farmWeek.meta.message || '아직 수집된 주간농사정보가 없습니다.' }}
        </p>
        <template v-else-if="farmWeek">
          <p class="farm-week-head">
            <span v-if="farmWeekSummary.section" class="badge badge--primary">{{ farmWeekSummary.section }}</span>
            <span class="muted">{{ farmWeekPeriod || farmWeek.data.title }}</span>
          </p>
          <p v-if="!farmWeekSummary.section" class="state muted">요약을 읽지 못했습니다. 원문에서 확인해 주세요.</p>
          <ul v-else class="farm-week">
            <li v-for="(it, i) in farmWeekSummary.items" :key="i">
              <strong v-if="it.topic">{{ it.topic }}</strong> {{ it.text }}
            </li>
          </ul>
          <p v-if="farmWeekSummary.hidden" class="more-count muted">외 {{ farmWeekSummary.hidden }}개</p>
          <p class="footnote">
            출처: {{ farmWeek.meta.source }}
            <a v-if="farmWeek.data.url" :href="farmWeek.data.url" target="_blank" rel="noopener noreferrer">원문 보기(PDF)</a>
          </p>
        </template>
      </article>

      <!-- ⑤ 특수 상황 과거 사례 요약 -->
      <article class="card">
        <header class="card-head">
          <h2 class="card-title">날씨·사건 뒤 가격<InfoTip term="event" /></h2>
          <RouterLink v-if="item" :to="{ name: 'cases', query: { item_id: item.item_id } }" class="more-link">
            자세히 ›
          </RouterLink>
        </header>
        <p v-if="!item" class="state muted">{{ noItemText }}</p>
        <LoadingSpinner v-else-if="casesLoading" size="sm" label="과거 사례를 불러오는 중…" />
        <div v-else-if="casesError" class="state">
          <p class="error">과거 사례를 불러오지 못했습니다.</p>
          <BaseButton @click="loadCases">다시 시도</BaseButton>
        </div>
        <p v-else-if="!caseRows.length" class="state muted">{{ item.name }}에는 아직 과거 사례가 없습니다.</p>
        <template v-else>
          <table class="cases">
            <thead>
              <tr>
                <th scope="col">사건</th>
                <th scope="col" class="num">4주 뒤</th>
                <th scope="col" class="num">평년<InfoTip term="normal" /></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in caseRows" :key="s.event_type">
                <th scope="row">
                  <RouterLink :to="{ name: 'cases', query: { item_id: item.item_id, event_type: s.event_type } }">
                    {{ caseTypeLabel(s.event_type, s.event_name) }} <span class="muted">{{ s.events }}건</span>
                  </RouterLink>
                </th>
                <td class="num change" :class="trendClass(s.change_w4)">{{ formatPct(s.change_w4) }}</td>
                <td class="num muted">{{ formatPct(s.normal_w4) }}</td>
              </tr>
            </tbody>
          </table>
          <p class="footnote">{{ caseMeta.notice }}</p>
        </template>
      </article>
    </div>

    <!-- 비회원 "지금 팔면" 체험: 가입 전에 품목·물량만으로 시장별 실수령액을 본다 (REQ-REC-007) -->
    <SellNowTrial v-if="isGuest && item" :item-id="item.item_id" :item-name="item.name" />
  </section>
</template>

<style scoped>
/* 공통 모양(카드·패널·배지·숫자 타일·각주)은 assets/ui.css. 여기에는 이 화면의 배치만 둔다 */

/* 머리말: 왼쪽 제목 + 브리핑(날짜로 시작), 오른쪽 품목 선택 + 날씨 */
.page-head {
  align-items: flex-start;
  gap: var(--space-4) var(--space-5);
}
.head-main {
  flex: 1 1 420px;
  min-width: 0;
}
.briefing {
  margin-top: var(--space-1);
  overflow-wrap: anywhere;
}
.briefing .muted {
  margin-right: var(--space-2);
}
/* 브리핑 조각은 링크지만 문장처럼 읽히게 밑줄만 옅게 */
.briefing a {
  color: inherit;
  text-decoration: underline;
  text-decoration-color: var(--color-border-hover);
  text-decoration-thickness: 1px;
  text-underline-offset: 3px;
}
.briefing a:hover {
  color: var(--color-heading);
  text-decoration-color: currentColor;
}
.head-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: var(--space-3);
  min-width: 0;
}
.item-select {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}

/* 가입·관심 품목 안내: 흰 면 한 줄. 강조색은 버튼 하나에만 쓴다 */
.onboarding {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
  padding: var(--space-4) var(--space-5);
  border-radius: var(--radius-lg);
  background: var(--color-background);
}
.onboarding-title {
  font-weight: 700;
  color: var(--color-heading);
}
.onboarding p a {
  color: var(--color-primary);
}

/* 채팅 입력: '바로 하기' 카드 아래쪽, 가는 선으로만 나눈다 */
.ask {
  margin-top: auto;
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border);
}
.ask-label {
  display: block;
  margin-bottom: var(--space-2);
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-heading);
}
.ask-row {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.ask-row textarea {
  flex: 1;
  min-width: 0;
  min-height: 44px;
  padding: var(--space-3) var(--space-4);
  border: 1px solid transparent;
  border-radius: var(--radius);
  background: var(--color-background-soft);
  color: var(--color-text);
  resize: none; /* 검색창처럼 한 줄. 긴 질문은 채팅 화면에서 */
}
.ask-row textarea:focus {
  outline: none;
  border-color: var(--color-heading);
  background: var(--color-background);
  box-shadow: var(--focus-ring);
}
.ask-row :deep(.base-button) {
  min-height: 44px;
}
.ask-meta {
  margin-top: var(--space-2);
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.ask-meta a {
  color: var(--color-text-muted);
}

/* 핵심 숫자 줄: PC 3칸, 좁으면 1칸. 화면에서 가장 먼저 읽히는 곳 */
.prices {
  margin-bottom: var(--space-4);
}
.stat-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
.tile {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
/* 큰 숫자 옆에 증감 배지를 같은 줄에 */
.tile-value {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
}
.market-grid {
  display: grid;
  /* auto-fit: 칸 수가 적어도 패널 폭을 꽉 채운다 */
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-3);
  margin-top: var(--space-3);
  padding: 0;
  list-style: none;
}
.market-grid li {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
/* 경매 중인 시장이 있는 동안 끝난 시장은 한 단계 흐리게 */
.market-grid li.dim {
  opacity: 0.7;
}
.tile-price {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
  font-size: var(--font-size-lg);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--color-heading);
}
.panel-note {
  margin-top: var(--space-2);
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.status {
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
/* 최근 1시간 안에 낙찰이 있으면(경매 중) 초록 점 */
.status.active {
  font-weight: 700;
  color: var(--color-heading);
}
.status.active::before {
  content: '';
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: var(--space-1);
  border-radius: 50%;
  background: var(--color-primary);
  vertical-align: middle;
}

/* 카드 격자: PC 3칸, 태블릿 2칸, 모바일 1칸. 첫 줄은 오늘 할 일(알림·농작업·바로 하기), 둘째 줄은 자세히 */
.grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}
/* 각주가 카드 바닥에 붙도록 카드 안을 세로로 쌓는다 */
.grid > .card {
  display: flex;
  flex-direction: column;
}
@media (max-width: 1023px) {
  .grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 699px) {
  .grid,
  .stat-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .onboarding {
    flex-direction: column;
    align-items: flex-start;
  }
  .head-side {
    align-items: flex-start;
  }
}

/* 바로 하기: 한 줄에 할 일 이름 + 짧은 설명 + 화살표 */
.actions {
  padding: 0;
  margin-bottom: var(--space-3);
  list-style: none;
}
.actions li + li {
  border-top: 1px solid var(--color-border);
}
.action {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0 var(--space-2);
  align-items: center;
  padding: var(--space-2) 0;
  color: var(--color-text);
  text-decoration: none;
}
.action-label {
  font-weight: 700;
  color: var(--color-heading);
}
.action-hint {
  grid-column: 1;
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.action-arrow {
  grid-column: 2;
  grid-row: 1 / span 2;
  color: var(--color-text-muted);
}
.action:hover .action-label,
.action:hover .action-arrow {
  color: var(--color-primary);
}

/* 안 읽은 알림 수 */
.count {
  min-width: 20px;
  padding: 0 var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--color-danger);
  color: var(--color-on-danger);
  font-size: var(--font-size-xs);
  line-height: 20px;
  text-align: center;
}

/* 카드 안 목록은 테두리 상자 대신 가는 선으로만 나눈다 */
.rank,
.alerts,
.tasks,
.farm-week {
  padding: 0;
  list-style: none;
}
.rank li + li,
.alerts li + li,
.tasks li + li,
.farm-week li + li {
  border-top: 1px solid var(--color-border);
}

/* ② 예측 순위 */
.sub {
  margin-bottom: var(--space-1);
  font-size: var(--font-size-sm);
}
.rank li {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr) auto;
  gap: 0 var(--space-2);
  align-items: baseline;
  padding: var(--space-2) 0;
}
.rank-no {
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-text-muted);
}
/* 1위만 강조한다 */
.rank li:first-child .rank-no {
  color: var(--color-primary);
}
.market {
  font-weight: 700;
  color: var(--color-heading);
}
.rank .price {
  font-weight: 700;
  color: var(--color-heading);
}
.range {
  grid-column: 2;
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.change {
  font-size: var(--font-size-sm);
  font-weight: 700;
}

/* ③ 알림 */
.alert {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) 0;
  color: var(--color-text);
  text-decoration: none;
}
.alert:hover .title {
  color: var(--color-primary);
}
.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.title {
  font-weight: 700;
  color: var(--color-heading);
  overflow-wrap: anywhere;
}

/* ④ 할 일 */
.tasks li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 0 var(--space-2);
  align-items: baseline;
  padding: var(--space-2) 0;
}
.task {
  font-weight: 700;
  color: var(--color-heading);
  overflow-wrap: anywhere;
}
.period {
  grid-column: 2;
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.farm-week-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
  font-size: var(--font-size-sm);
}
.farm-week li {
  padding: var(--space-2) 0;
  line-height: 1.5;
}
.farm-week strong {
  font-weight: 700;
  color: var(--color-heading);
}
.footnote a {
  margin-left: var(--space-1);
  color: var(--color-primary);
}
.more-count {
  margin-top: var(--space-1);
  font-size: var(--font-size-sm);
}
.callout {
  margin-top: var(--space-2);
}

/* ⑤ 사례 표 */
.cases {
  width: 100%;
  border-collapse: collapse;
}
.cases th,
.cases td {
  padding: var(--space-2) var(--space-1);
  border-bottom: 1px solid var(--color-border);
  text-align: left;
}
.cases tr:last-child th,
.cases tr:last-child td {
  border-bottom: 0;
}
.cases thead th {
  font-size: var(--font-size-xs);
  font-weight: 700;
  color: var(--color-text-muted);
}
.cases tbody th {
  font-weight: 500;
}
.cases .num {
  text-align: right;
}
.cases a {
  color: var(--color-heading);
  text-decoration: none;
}
.cases a:hover {
  color: var(--color-primary);
}
</style>

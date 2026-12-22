<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { fetchRealtimePrices, fetchSettledPrices } from '@/api/prices'
import BaseButton from '@/components/common/BaseButton.vue'
import InfoTip from '@/components/common/InfoTip.vue'
import InterestMarketStar from '@/components/common/InterestMarketStar.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import MarketMap from './MarketMap.vue'
import { useAuthStore } from '@/stores/auth'
import { formatWon, priceChange, summarizeRealtime } from '@/utils/dashboard'
import { addDays, formatKstDateTime, todayKst } from '@/utils/dates'
import { buildMarketPoints } from '@/utils/marketMap'
import { realtimeState, realtimeStatusText } from '@/utils/realtime'

// 홈(SCR-003) 도매시장 가격 지도. 탭으로 실시간 경매가(REQ-PRC-004)와 날짜별 정산가(REQ-PRC-003)를 바꿔 본다.
// 시장 좌표는 GET /api/markets, 가격은 GET /api/prices/realtime · GET /api/prices/compare.
const props = defineProps({
  item: { type: Object, default: null },
  markets: { type: Array, required: true },
  marketsStatus: { type: String, default: 'ready' }, // 시장 목록(지도 위치) 조회: 'loading' | 'ready' | 'failed'
})
defineEmits(['retry-markets'])

const TABS = [
  { key: 'realtime', label: '실시간 경매가' },
  { key: 'settled', label: '날짜별 정산가' },
]
const auth = useAuthStore()
const tab = ref('realtime')
const date = ref('') // 정산가 날짜. '' = 가장 최근 정산일 (서버가 고른다)
const MIN_DATE = '2000-01-01' // 서버가 받는 가장 이른 날짜 (backend/prices/views.py MIN_DATE)
const yesterday = () => addDays(todayKst(), -1)
const maxDate = ref(yesterday()) // 정산은 다음 날 반영되므로 어제까지
// 홈을 열어 둔 채 자정이 지나도 새 날짜를 고를 수 있게, 화면에 돌아오거나 날짜 칸에 다가갈 때 다시 잰다
const updateMaxDate = () => (maxDate.value = yesterday())
onMounted(() => document.addEventListener('visibilitychange', updateMaxDate))
onBeforeUnmount(() => document.removeEventListener('visibilitychange', updateMaxDate))

const rows = ref([])
const meta = ref(null)
const loadedAt = ref(new Date()) // "경매 중" 판단의 기준 시각
const loading = ref(false)
const notReady = ref('') // 503 DATA_NOT_READY: 오늘 수집 전 (오류가 아니라 안내)
const failed = ref(false)

// 품목·탭·날짜를 빠르게 바꿔도 마지막에 고른 것의 응답만 쓴다
let seq = 0
async function load() {
  if (!props.item) return
  const mySeq = ++seq
  loading.value = true
  notReady.value = ''
  failed.value = false
  try {
    const id = props.item.item_id
    const res = tab.value === 'realtime' ? await fetchRealtimePrices(id) : await fetchSettledPrices(id, date.value)
    if (mySeq !== seq) return
    rows.value = res.data
    meta.value = res.meta
    loadedAt.value = new Date()
  } catch (e) {
    if (mySeq !== seq) return
    rows.value = []
    meta.value = null
    if (e.apiError?.code === 'DATA_NOT_READY') notReady.value = e.apiError.message
    else failed.value = true
  } finally {
    if (mySeq === seq) loading.value = false
  }
}

// 품목·탭·날짜가 바뀌면 앞 가격을 지운다 (감자 가격이 사과로, 21일 가격이 20일 확정가로 잠깐 보이지 않게)
watch([() => props.item?.item_id, tab, date], () => {
  updateMaxDate()
  rows.value = []
  meta.value = null
  load()
}, { immediate: true })

// 정산가: 지금 보고 있는 날짜 (고르지 않았으면 서버가 고른 최근 정산일)
const shownDate = computed(() => date.value || meta.value?.date || '')
function setDate(value) {
  updateMaxDate()
  if (value >= MIN_DATE && value <= maxDate.value) date.value = value
}
// 오늘 수집 전 안내의 버튼: 전에 고른 날짜가 남아 있어도 가장 최근 정산일을 보여 준다
function showLatestSettled() {
  date.value = ''
  tab.value = 'settled'
}
function moveDate(days) {
  if (shownDate.value) setDate(addDays(shownDate.value, days))
}

// 거래가 있는 시장, 비싼 순 (목록)
const traded = computed(() => rows.value.filter((r) => r.avg_price != null).sort((a, b) => b.avg_price - a.avg_price))

// 처음 고를 시장: 관심 시장 → 내 시도의 시장 → 거래량 1위. 직접 고르면 품목·날짜를 바꿔도 그 시장을 이어 본다
const lead = computed(() =>
  summarizeRealtime(rows.value.map((r) => ({ ...r, status: r.avg_price == null ? 'no_trade' : 'closed' })), 1, {
    interestMarketIds: (auth.user?.interest_markets ?? []).map((m) => m.market_id),
    localMarketIds: auth.user?.sido ? props.markets.filter((m) => m.sido === auth.user.sido).map((m) => m.market_id) : [],
  }),
)
const LEAD_REASON = { interest: '내 관심 시장', local: '내 지역 시장', volume: '거래량 1위' }
const pickedId = ref(null)
const selectedId = computed(() => pickedId.value ?? lead.value.rows[0]?.market_id ?? null)
const selected = computed(() => rows.value.find((r) => r.market_id === selectedId.value) ?? null)

// 직전 거래일 확정가 대비 등락 (실시간 경매가에만 있다). 오르면 빨강, 내리면 파랑
function changeOf(row) {
  const c = priceChange(row)
  if (!c) return null
  const diff = Math.round(c.diff)
  if (!diff) return { cls: '', text: '변동 없음', short: '변동 없음' }
  const arrow = diff > 0 ? '▲' : '▼'
  const pct = `${c.pct > 0 ? '+' : ''}${c.pct.toFixed(1)}%`
  return {
    cls: diff > 0 ? 'up' : 'down',
    text: `${arrow} ${Math.abs(diff).toLocaleString('ko-KR')}원 (${pct})`,
    short: `${arrow} ${pct}`,
  }
}
const selectedChange = computed(() => (selected.value ? changeOf(selected.value) : null))
const monthDay = (s) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`
const formatKg = (v) => `${Math.round(v ?? 0).toLocaleString('ko-KR')}kg`

// 지도 점: 자리가 모자라면 거래량이 많은 시장의 가격표를 먼저 단다
const points = computed(() => {
  const byId = new Map(rows.value.map((r) => [r.market_id, r]))
  return buildMarketPoints(props.markets, rows.value)
    .map((p) => ({ ...p, trend: changeOf(byId.get(p.market_id))?.cls ?? '' }))
    .sort((a, b) => b.volume - a.volume)
})

// 지도에 시장이나 가격을 보여 줄 수 없는 까닭. 모든 시장이 "거래 없음"으로 보이거나 빈 지도만 남지 않게 한다 (빈 문자열이면 정상).
// 위치를 못 받으면 점이 하나도 없으므로 가격 상태보다 먼저 알린다 (가격 상태는 옆 목록에도 나온다)
const mapNotice = computed(() => {
  if (!props.item) return '품목 정보가 없어 가격을 표시할 수 없습니다.'
  if (props.marketsStatus === 'failed') return '시장 위치를 불러오지 못했습니다. 시장별 가격은 목록에서 볼 수 있습니다.'
  if (props.marketsStatus === 'loading') return '시장 위치를 불러오는 중…'
  if (loading.value && !rows.value.length) return '시장별 가격을 불러오는 중…'
  if (notReady.value) return '오늘 경매가가 아직 수집되지 않았습니다.'
  if (failed.value) return '시장별 가격을 불러오지 못했습니다.'
  return ''
})

const mapRef = ref(null)
</script>

<template>
  <section class="panel prices">
    <header class="panel-head">
      <h2 class="panel-title">{{ item ? `${item.name} 도매시장 가격` : '도매시장 가격' }}</h2>
      <RouterLink v-if="item" :to="{ name: 'prices', query: { item_id: item.item_id } }" class="more-link">
        가격 통계 ›
      </RouterLink>
    </header>

    <div class="card">
      <div class="bar">
        <div class="tabs" role="tablist" aria-label="가격 종류">
          <button
            v-for="t in TABS"
            :id="`price-tab-${t.key}`"
            :key="t.key"
            type="button"
            role="tab"
            aria-controls="price-map-panel"
            :aria-selected="tab === t.key"
            :class="{ active: tab === t.key }"
            @click="tab = t.key"
          >
            {{ t.label }}
          </button>
        </div>
        <p v-if="tab === 'realtime'" class="basis">
          확정 전<InfoTip term="confirmed" />
          <template v-if="meta?.collected_at"> · 마지막 수집 {{ formatKstDateTime(meta.collected_at) }}</template>
          <button type="button" class="text-button" :disabled="loading || !item" @click="load">새로고침</button>
        </p>
        <div v-else class="basis" @pointerenter="updateMaxDate" @focusin="updateMaxDate">
          <button
            type="button"
            class="step"
            aria-label="하루 전"
            :disabled="!shownDate || shownDate <= MIN_DATE"
            @click="moveDate(-1)"
          >
            ‹
          </button>
          <!-- 연도를 치는 동안의 값(0002년)은 넘기고, 칸을 떠날 때 보던 날짜로 되돌린다 -->
          <input
            type="date"
            aria-label="정산 날짜"
            :value="shownDate"
            :min="MIN_DATE"
            :max="maxDate"
            @change="setDate($event.target.value)"
            @blur="$event.target.value = shownDate"
          />
          <button
            type="button"
            class="step"
            aria-label="하루 뒤"
            :disabled="!shownDate || shownDate >= maxDate"
            @click="moveDate(1)"
          >
            ›
          </button>
          <button v-if="date" type="button" class="text-button" @click="date = ''">최근 정산일</button>
        </div>
      </div>

      <div id="price-map-panel" class="body" role="tabpanel" :aria-labelledby="`price-tab-${tab}`">
        <div class="map-area">
          <MarketMap
            ref="mapRef"
            class="map"
            :points="points"
            :selected-id="selectedId"
            :notice="mapNotice"
            @select="pickedId = $event"
          >
            <BaseButton v-if="marketsStatus === 'failed'" @click="$emit('retry-markets')">시장 위치 다시 불러오기</BaseButton>
          </MarketMap>
          <button type="button" class="reset" @click="mapRef?.reset()">전국 보기</button>
        </div>

        <div class="side" :aria-busy="loading">
          <p v-if="!item" class="muted">품목 목록을 불러오지 못했습니다. 새로고침해 주세요.</p>
          <LoadingSpinner v-else-if="loading && !rows.length" size="sm" label="시장별 가격을 불러오는 중…" />
          <div v-else-if="notReady" class="state">
            <p class="muted">{{ notReady }} 경매는 보통 새벽부터 오전 11시쯤까지 열립니다.</p>
            <BaseButton @click="showLatestSettled">최근 정산가 보기</BaseButton>
          </div>
          <div v-else-if="failed" class="state">
            <p class="error">시장별 가격을 불러오지 못했습니다.</p>
            <BaseButton @click="load">다시 시도</BaseButton>
          </div>
          <p v-else-if="!traded.length" class="muted">
            {{ tab === 'realtime' ? '오늘은 아직 거래된 시장이 없습니다.' : shownDate ? '이날은 정산된 거래가 없습니다. 일요일·휴장일일 수 있으니 다른 날짜를 골라 보세요.' : '이 품목은 정산 기록이 없습니다.' }}
          </p>
          <template v-else>
            <!-- 고른 시장 -->
            <div v-if="selected" class="picked" aria-live="polite">
              <p class="stat-label">
                <strong>{{ selected.market_name }}</strong><InterestMarketStar :market-id="selected.market_id" />
                <span v-if="!pickedId && lead.leadReason" class="badge">{{ LEAD_REASON[lead.leadReason] }}</span>
              </p>
              <template v-if="selected.avg_price != null">
                <p class="picked-price">
                  <span class="stat-value">{{ formatWon(selected.avg_price) }}<span class="stat-unit">/kg</span></span>
                  <span v-if="selectedChange" class="badge" :class="selectedChange.cls">{{ selectedChange.text }}</span>
                </p>
                <template v-if="tab === 'realtime'">
                  <p class="status" :class="realtimeState(selected, loadedAt)">{{ realtimeStatusText(selected, loadedAt) }}</p>
                  <p v-if="selectedChange" class="stat-meta">직전 거래일({{ monthDay(selected.prev_trade_date) }}) 확정가 대비</p>
                  <p v-if="selected.min_price != null && selected.max_price != null" class="stat-meta">
                    최저 {{ formatWon(selected.min_price) }} ~ 최고 {{ formatWon(selected.max_price) }}
                  </p>
                  <p class="stat-meta">{{ formatKg(selected.volume_kg) }} · {{ selected.trade_count }}건 거래</p>
                </template>
                <p v-else class="stat-meta">{{ shownDate }} 확정 평균가 · {{ formatKg(selected.volume_kg) }}</p>
              </template>
              <p v-else class="muted">{{ tab === 'realtime' ? '오늘 거래 없음' : '이날 거래 없음' }}</p>
              <RouterLink
                :to="{ name: 'prices', query: { item_id: item.item_id, market_id: selected.market_id } }"
                class="more-link"
              >
                이 시장 가격 흐름 ›
              </RouterLink>
            </div>

            <!-- 거래 시장 목록: 지도에서 가격표가 겹쳐 점으로 남은 시장도 여기서 고른다 -->
            <p class="list-head">거래 시장 {{ traded.length }}곳 · 비싼 순</p>
            <ul class="list">
              <li v-for="r in traded" :key="r.market_id">
                <button type="button" :aria-pressed="r.market_id === selectedId" @click="pickedId = r.market_id">
                  <span class="list-name">{{ r.market_name }}<InterestMarketStar :market-id="r.market_id" /></span>
                  <span v-if="changeOf(r)" class="list-change" :class="changeOf(r).cls">{{ changeOf(r).short }}</span>
                  <span class="list-price">{{ formatWon(r.avg_price) }}</span>
                </button>
              </li>
            </ul>
          </template>
        </div>
      </div>

      <p class="footnote">
        시장별 평균가(원/kg).
        {{ tab === 'realtime' ? '글자색은 직전 거래일 확정가보다 오르면 빨강, 내리면 파랑입니다.' : '정산이 끝난 확정 가격입니다.' }}
        <template v-if="!mapNotice">회색 점은 거래가 없는 시장입니다.</template> 지도를 확대하면 가려진 가격표가 보입니다.
      </p>
    </div>
  </section>
</template>

<style scoped>
.prices {
  margin-bottom: var(--space-4);
}
.bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
  margin-bottom: var(--space-4);
  box-shadow: inset 0 -1px 0 var(--color-border);
}
.tabs {
  display: flex;
  gap: var(--space-5);
}
.tabs button {
  padding: var(--space-2) 0;
  border: 0;
  border-bottom: 2px solid transparent;
  background: none;
  color: var(--color-text-muted);
  font: inherit;
  font-weight: 700;
  cursor: pointer;
}
.tabs button.active {
  border-bottom-color: var(--color-heading);
  color: var(--color-heading);
}
.basis {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  min-height: 44px;
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.basis input {
  min-height: 36px;
  padding: var(--space-1) var(--space-2);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background-soft);
  color: var(--color-text);
  font: inherit;
}
:global([data-theme='dark'] .basis input) {
  color-scheme: dark;
}
.step {
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: var(--radius);
  background: var(--color-background-mute);
  color: var(--color-heading);
  font-size: var(--font-size-lg);
  cursor: pointer;
}
.text-button {
  min-height: 36px;
  padding: 0 var(--space-2);
  border: 0;
  background: none;
  color: var(--color-primary);
  font: inherit;
  cursor: pointer;
}
.step:disabled,
.text-button:disabled {
  opacity: 0.4;
  cursor: default;
}
.tabs button:focus-visible,
.step:focus-visible,
.text-button:focus-visible,
.reset:focus-visible,
.list button:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

/* PC: 왼쪽 지도, 오른쪽 고른 시장 + 목록. 좁으면 위아래로 쌓는다 */
.body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 280px;
  gap: var(--space-5);
  height: 760px; /* 전국 시장이 확대 단계 8에 다 들어오는 높이 */
}
.map-area {
  position: relative;
  min-height: 0;
}
.map {
  height: 100%;
}
.reset {
  position: absolute;
  top: 10px;
  right: 10px;
  min-height: 34px;
  padding: 0 var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  color: var(--color-heading);
  font: inherit;
  font-size: var(--font-size-sm);
  cursor: pointer;
}
.side {
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.picked {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
  padding-bottom: var(--space-4);
  border-bottom: 1px solid var(--color-border);
}
.picked-price {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0 var(--space-2);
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
.list-head {
  padding: var(--space-3) 0 var(--space-1);
  font-size: var(--font-size-xs);
  color: var(--color-text-muted);
}
.list {
  flex: 1;
  min-height: 0;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}
.list button {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto 72px;
  gap: var(--space-2);
  align-items: center;
  width: 100%;
  min-height: 40px;
  padding: 0 var(--space-2);
  border: 0;
  border-radius: var(--radius);
  background: none;
  color: var(--color-text);
  font: inherit;
  font-size: var(--font-size-sm);
  font-variant-numeric: tabular-nums;
  text-align: left;
  cursor: pointer;
}
.list button:focus-visible {
  box-shadow: inset var(--focus-ring);
}
.list button:hover,
.list button[aria-pressed='true'] {
  background: var(--color-background-mute);
}
.list-change {
  font-size: var(--font-size-xs);
}
.list-price {
  grid-column: 3;
  font-weight: 700;
  text-align: right;
  color: var(--color-heading);
}
@media (max-width: 899px) {
  .body {
    grid-template-columns: minmax(0, 1fr);
    height: auto;
  }
  .map-area {
    height: 480px;
  }
  .list {
    max-height: 280px;
  }
}
</style>

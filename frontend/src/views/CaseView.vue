<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import http from '@/api/http'
import { fetchCases } from '@/api/alerts'
import CaseChangeChart from '@/components/cases/CaseChangeChart.vue'
import BaseButton from '@/components/common/BaseButton.vue'
import ItemSelect from '@/components/common/ItemSelect.vue'
import InfoTip from '@/components/common/InfoTip.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { useAuthStore } from '@/stores/auth'
import { useCurrentItemStore } from '@/stores/currentItem'
import { CASE_TYPES, SEASON_DAYS, WEEKS, averageCases, caseSeries, caseTypeLabel, formatPct, isSameSeason, nearHoliday } from '@/utils/alerts'
import { addDays, todayKst } from '@/utils/dates'

// SCR-010 과거 사례 리포트 (REQ-HIS-001·002, docs/api.md 2.4 GET /api/cases). 로그인 없이 볼 수 있다.
// 품목(제목 줄) → 종류별 4주 뒤 요약(meta.summary) → 시기·사건 종류 선택 → 차트(종류 평균 또는 고른 사례) → 사례 목록.
// - 품목마다 한 번만 부른다(event_type 없이). 사례가 품목·종류당 수십 건이라 종류는 화면에서 거른다 → 종류를 바꿔도 요청이 없다.
// - 주소의 ?item_id=&event_type= 와 맞춘다. 알림 상세의 "과거 사례 자세히 보기"가 이 주소로 온다.
// - meta.notice("참고 정보이지 원인이 아님")는 요약 줄과 차트 사이에 항상 보인다 (REQ-HIS-002).
// - 시기: 처음엔 "지금 시기"(오늘과 달·일이 앞뒤 4주 안에 시작된 사례)만 보여 준다. 날씨·출하는 해마다 비슷한 때 오므로
//   지금과 가까운 계절의 사례가 더 참고가 된다. 이때 평균은 서버 summary(전체 시기) 대신 화면에서 다시 낸다.
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const currentItem = useCurrentItemStore()

const items = ref([])
const itemsError = ref('')
// 주소 → 다른 화면에서 고른 품목 → 첫 관심 품목 (목록을 기다리지 않고 바로 정한다)
const itemId = ref(
  Number(route.query.item_id) || currentItem.itemId || auth.user?.interest_items?.[0]?.item_id || null,
)
const type = ref(CASE_TYPES.some((t) => t.value === route.query.event_type) ? route.query.event_type : '')

const cases = ref([])
const meta = ref(null)
const loading = ref(false)
const errorMessage = ref('')
const canRetry = ref(true)
const selectedKey = ref(null) // 고른 사례 (null = 종류 평균)
const chartBox = ref(null)

const SCOPES = [
  { value: 'season', label: '지금 시기' },
  { value: 'all', label: '전체 시기' },
]
const scope = ref('season')
const today = todayKst()
const md = (d) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`
const seasonText = `${md(addDays(today, -SEASON_DAYS))} ~ ${md(addDays(today, SEASON_DAYS))}` // 예: 10/21 ~ 12/16

const itemName = computed(() => items.value.find((i) => i.item_id === itemId.value)?.name ?? '')

onMounted(async () => {
  try {
    const res = await http.get('/items')
    items.value = res.data.data
  } catch {
    itemsError.value = '품목 목록을 불러오지 못했습니다.'
  }
})

let seq = 0
async function load() {
  if (!itemId.value) return
  const mySeq = ++seq
  loading.value = true
  errorMessage.value = ''
  selectedKey.value = null
  try {
    const res = await fetchCases({ itemId: itemId.value })
    if (mySeq !== seq) return
    cases.value = res.data
    meta.value = res.meta
    // 시기: 지금 시기 사례가 하나도 없거나, 고른 종류(알림에서 온 종류 등)가 지금 시기에만 없으면 전체 시기로
    if (seasonEmpty.value || (countIn(type.value, 'all') && !countIn(type.value, 'season'))) scope.value = 'all'
    else scope.value = 'season'
    // 고른 종류에 사례가 없으면 사례가 있는 첫 종류로 (알림에서 왔는데 그 종류가 없을 때도)
    if (!countOf(type.value)) type.value = CASE_TYPES.find((t) => countOf(t.value))?.value ?? ''
  } catch (e) {
    if (mySeq !== seq) return
    cases.value = []
    meta.value = null
    const api = e.apiError ?? {}
    canRetry.value = !(api.status === 400 || api.status === 404) // 잘못된 품목은 다시 불러도 같다
    errorMessage.value =
      api.status === 404 ? '없는 품목입니다.' : api.status === 400 ? api.message : '과거 사례를 불러오지 못했습니다.'
  } finally {
    if (mySeq === seq) loading.value = false
  }
}

watch(itemId, load, { immediate: true })
// 새로고침 직후에는 로그인 정보(/users/me)가 늦게 온다 (이 화면은 로그인 없이 열려 기다리지 않는다) → 오면 관심 품목으로
watch(
  () => auth.user,
  (u) => {
    if (!itemId.value) itemId.value = u?.interest_items?.[0]?.item_id ?? null
  },
)
// 주소와 맞춘다 (새로고침·공유해도 같은 화면). replace: 종류를 바꿀 때마다 뒤로 가기 기록이 쌓이지 않게
watch([itemId, type], ([i, t]) => {
  router.replace({ query: { ...(i ? { item_id: i } : {}), ...(t ? { event_type: t } : {}) } })
  currentItem.set(i) // 다른 화면에서도 이어 보이게
  selectedKey.value = null
})

const summaryOf = (t) => meta.value?.summary?.find((s) => s.event_type === t) ?? null
// 맨 위 요약 줄: 종류 순서는 화면 공통(CASE_TYPES)을 따르고, 사례가 있는 종류만 (홈 화면 사례 카드와 같은 규칙)
const summaryRows = computed(() => CASE_TYPES.map((t) => summaryOf(t.value)).filter(Boolean))
// 시기 s에서 종류 t의 사례 수
const inScope = (c, s) => s === 'all' || isSameSeason(c.event_start, today)
const countIn = (t, s) => cases.value.filter((c) => c.event_type === t && inScope(c, s)).length
const countOf = (t) => countIn(t, scope.value)
const seasonEmpty = computed(() => !cases.value.some((c) => inScope(c, 'season')))

// 시기를 바꿨는데 고른 종류에 사례가 없으면 사례가 있는 첫 종류로
watch(scope, () => {
  if (!countOf(type.value)) type.value = CASE_TYPES.find((t) => countOf(t.value))?.value ?? ''
  selectedKey.value = null
})

const keyOf = (c) => `${c.event_type}:${c.event_start}`
const list = computed(() => cases.value.filter((c) => c.event_type === type.value && inScope(c, scope.value)))
const selected = computed(() => list.value.find((c) => keyOf(c) === selectedKey.value) ?? null)
const typeLabel = computed(() => CASE_TYPES.find((t) => t.value === type.value)?.label ?? '')

// 차트: 사례를 고르면 그 사례의 시장 평균, 아니면 종류 평균 (전체 시기는 서버 meta.summary, 지금 시기는 화면에서 다시 낸 평균)
const chartRow = computed(
  () => selected.value?.avg ?? (scope.value === 'all' ? summaryOf(type.value) : averageCases(list.value)),
)
const scopeLabel = computed(() => (scope.value === 'season' ? '지금 시기' : '전체 시기'))
const series = computed(() => caseSeries(chartRow.value))

async function select(c) {
  selectedKey.value = selectedKey.value === keyOf(c) ? null : keyOf(c)
  await nextTick()
  chartBox.value?.scrollIntoView({ block: 'start', behavior: 'smooth' }) // 모바일에서 아래 목록을 눌러도 차트가 보이게
}

const period = (c) => (c.event_start === c.event_end ? c.event_start : `${c.event_start} ~ ${c.event_end}`)
function placesText(c) {
  if (!c.places?.length) return c.sido
  const head = c.places.slice(0, 3).join(', ')
  return c.places.length > 3 ? `${head} 외 ${c.places.length - 3}곳` : head
}
const won = (v) => (v == null ? '–' : `${Math.round(v).toLocaleString('ko-KR')}원`)
</script>

<template>
  <section class="cases">
    <header class="page-head">
      <div class="head-main">
        <h1 class="page-title">날씨·사건 뒤 가격</h1>
        <p class="lead">비슷한 사건이 있었던 뒤 몇 주 동안 도매 가격이 어떻게 움직였는지 평년과 나란히 봅니다.<InfoTip term="normal" /></p>
      </div>
      <div class="field">
        <label for="case-item">품목</label>
        <ItemSelect id="case-item" v-model="itemId" :items="items" />
        <p v-if="itemsError" class="error" role="alert">{{ itemsError }}</p>
      </div>
    </header>

    <EmptyState v-if="!itemId" title="품목을 고르세요" description="관심 품목을 등록하면 처음부터 그 품목으로 보여 드립니다." />
    <LoadingSpinner v-else-if="loading" label="과거 사례를 불러오는 중…" />
    <div v-else-if="errorMessage" class="state" role="alert">
      <p class="error">{{ errorMessage }}</p>
      <BaseButton v-if="canRetry" @click="load">다시 시도</BaseButton>
    </div>
    <EmptyState
      v-else-if="meta && !meta.summary.length"
      :title="`${itemName || '이 품목'}에는 아직 과거 사례가 없습니다`"
      description="주산지·수입량·병해충 조사(예찰) 자료가 있는 품목만 사례를 계산합니다."
    />

    <template v-else-if="meta">
      <!-- 한 줄 요약: 사건 종류별로 4주 뒤 가격이 어땠는지 (서버 meta.summary = 전체 시기 평균) -->
      <section class="panel summary">
        <header class="panel-head">
          <h2 class="panel-title">{{ itemName }} 사건 4주 뒤 가격</h2>
          <span>전체 시기 평균</span>
        </header>
        <dl class="stat-row">
          <div v-for="s in summaryRows" :key="s.event_type" class="card tile">
            <dt class="stat-label">{{ caseTypeLabel(s.event_type, s.event_name) }} <span class="muted">{{ s.events }}건</span></dt>
            <dd class="stat-value" :class="{ up: s.change_w4 > 0, down: s.change_w4 < 0 }">{{ formatPct(s.change_w4) }}</dd>
            <dd class="stat-meta">평년 {{ formatPct(s.normal_w4) }}</dd>
          </div>
        </dl>
      </section>

      <!-- REQ-HIS-002: 참고 정보 문구는 서버 문장을 그대로 -->
      <p class="callout notice" role="note">{{ meta.notice }}</p>

      <!-- 아래 차트·사례 목록을 조절하는 시기·종류 선택 -->
      <div class="scope">
        <div class="segmented" role="radiogroup" aria-label="사례 시기">
          <label
            v-for="s in SCOPES"
            :key="s.value"
            :class="{ active: scope === s.value, disabled: s.value === 'season' && seasonEmpty }"
          >
            <input v-model="scope" type="radio" name="case-scope" :value="s.value" :disabled="s.value === 'season' && seasonEmpty" />
            {{ s.label }}
          </label>
        </div>
        <p class="muted small">
          <template v-if="seasonEmpty">예년 이맘때({{ seasonText }})에 시작된 사례가 없어 전체 시기를 보여 드립니다.</template>
          <template v-else-if="scope === 'season'">오늘({{ md(today) }})과 가까운 예년 {{ seasonText }}에 시작된 사례만 봅니다.</template>
          <template v-else>계절과 관계없이 모든 사례를 봅니다.</template>
        </p>
      </div>

      <div class="chips" role="radiogroup" aria-label="사건 종류">
        <label
          v-for="t in CASE_TYPES"
          :key="t.value"
          :class="{ active: type === t.value, disabled: !countOf(t.value) }"
        >
          <input v-model="type" type="radio" name="case-type" :value="t.value" :disabled="!countOf(t.value)" />
          {{ t.label }} <span class="count">{{ countOf(t.value) }}건</span>
        </label>
      </div>

      <div ref="chartBox" class="card">
        <div class="chart-head">
          <h2 v-if="selected" class="card-title">{{ period(selected) }} {{ caseTypeLabel(selected.event_type, selected.event_name) }} <span class="muted">(시장 평균)</span></h2>
          <h2 v-else class="card-title">{{ itemName }} {{ typeLabel }} · {{ scopeLabel }} {{ list.length }}건 평균</h2>
          <button v-if="selected" type="button" class="link" @click="selectedKey = null">전체 평균 보기</button>
        </div>
        <p class="muted small">사건이 시작된 주의 가격을 기준(0%)으로 1~4주 뒤 변화율입니다.</p>
        <CaseChangeChart :change="series.change" :normal="series.normal" :label="`${typeLabel} 사례 가격 변화 차트`" />
        <p v-if="selected && nearHoliday(selected.base_week)" class="callout callout--danger warn">
          명절(설·추석) 전후 사례입니다. 평년 값은 다른 해 같은 주차 평균이라 명절 시기가 1~3주 어긋날 수 있어요.
        </p>

        <div v-if="selected" class="table-wrap">
          <table>
            <caption class="sr-only">시장별 가격 변화</caption>
            <thead>
              <tr>
                <th scope="col">시장</th>
                <th scope="col" class="num">기준 가격(kg)</th>
                <th v-for="w in WEEKS" :key="w" scope="col" class="num">{{ w }}주 뒤</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in selected.markets" :key="m.market_id">
                <th scope="row">{{ m.market_name }}</th>
                <td class="num">{{ won(m.base_price) }}</td>
                <td v-for="w in WEEKS" :key="w" class="num">
                  {{ formatPct(m[`change_w${w}`]) }}
                  <span class="muted small">평년 {{ formatPct(m[`normal_w${w}`]) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 같은 모양의 사례 카드 여러 장을 패널 하나로 묶는다 -->
      <section class="panel">
      <header class="panel-head">
        <h2 class="panel-title">{{ typeLabel }} 사례 · {{ scopeLabel }} {{ list.length }}건 <span class="muted small">최신순 · 눌러서 차트로 보기</span></h2>
      </header>
      <ul class="panel-body list">
        <li v-for="c in list" :key="keyOf(c)">
          <button
            type="button"
            class="card case"
            :class="{ active: keyOf(c) === selectedKey }"
            :aria-pressed="keyOf(c) === selectedKey"
            @click="select(c)"
          >
            <span class="case-head">
              <strong>{{ period(c) }}</strong>
              <span class="muted">{{ placesText(c) }}</span>
              <span v-if="c.share != null" class="muted">주산지 물량 {{ c.share.toFixed(1) }}%</span>
              <span v-if="nearHoliday(c.base_week)" class="badge badge--danger">명절 전후</span>
            </span>
            <span class="weeks">
              <span v-for="(v, i) in caseSeries(c.avg).change" :key="i" class="week">
                <span class="muted small">{{ i + 1 }}주 뒤</span>
                <span class="pct" :class="{ up: v > 0, down: v < 0 }">{{ formatPct(v) }}</span>
                <span class="muted small">평년 {{ formatPct(caseSeries(c.avg).normal[i]) }}</span>
              </span>
            </span>
          </button>
        </li>
      </ul>
      </section>
    </template>
  </section>
</template>

<style scoped>
/* 제목 줄: 왼쪽 제목 + 설명 문장(한 묶음), 오른쪽 품목 선택 */
.head-main {
  flex: 1 1 420px;
  min-width: 0;
}
.lead {
  margin-top: var(--space-1);
  color: var(--color-text-muted);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  max-width: 320px;
  min-width: 0;
}
/* 요약 줄: 사건 종류마다 한 칸. 종류 수가 품목마다 달라 폭에 맞춰 채운다 */
.summary {
  margin-bottom: var(--space-4);
}
.stat-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-3);
}
.tile {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.field label {
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-heading);
}
.scope {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-3);
  margin-bottom: var(--space-3);
}
.segmented {
  display: flex;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius-pill);
}
.segmented label {
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  font-size: var(--font-size-sm);
  cursor: pointer;
}
.segmented label.active {
  background: var(--color-heading);
  color: var(--color-background);
}
.segmented label.disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.segmented label:has(input:focus-visible) {
  box-shadow: var(--focus-ring);
}
.segmented input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin-bottom: var(--space-3);
}
.chips label {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius-pill);
  font-size: var(--font-size-sm);
  cursor: pointer;
}
.chips label.active {
  background: var(--color-heading);
  border-color: var(--color-heading);
  color: var(--color-background);
}
.chips label.disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.chips label:has(input:focus-visible) {
  box-shadow: var(--focus-ring);
}
.chips input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.count {
  font-variant-numeric: tabular-nums;
}
.notice {
  margin-bottom: var(--space-3);
}
.cases > .card {
  margin-bottom: var(--space-4);
  scroll-margin-top: var(--space-3);
}
.chart-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-1) var(--space-3);
}
.small {
  font-size: var(--font-size-sm);
}
.warn {
  margin-top: var(--space-2);
}
.link {
  border: 0;
  background: none;
  color: var(--color-primary);
  font: inherit;
  cursor: pointer;
}
.table-wrap {
  position: relative; /* 안쪽 caption.sr-only(절대 위치)가 스크롤 상자 밖으로 빠져 페이지를 넓히지 않게 (K24) */
  margin-top: var(--space-3);
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  padding: var(--space-2);
  border-bottom: 1px solid var(--color-border);
  text-align: left;
  white-space: nowrap;
  vertical-align: top;
}
thead th {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
  font-weight: 700;
}
/* 위 th, td의 왼쪽 정렬이 전역 .num보다 우선하므로 오른쪽 정렬만 다시 적는다 */
.num {
  text-align: right;
}
td.num .small {
  display: block;
}
.list {
  list-style: none;
  padding: 0;
}
/* 카드 모양은 전역 .card. 여기서는 버튼 기본값을 지우고 안쪽 배치만 정한다 */
.case {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  color: var(--color-text);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.case:hover {
  background: var(--color-background-soft);
}
.case.active {
  border-color: var(--color-primary);
}
.case-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px var(--space-2);
}
.weeks {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-1);
}
.week {
  display: flex;
  flex-direction: column;
  font-variant-numeric: tabular-nums;
}
.pct {
  font-weight: 700;
}
</style>

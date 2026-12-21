<script setup>
import { computed, ref, watch } from 'vue'
import { fetchFarmLog } from '@/api/myfarm'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { monthGrid, monthLabel, shiftMonth } from '@/utils/myfarm'

// 농사 일지 달력 (REQ-AGT-012, SCR-003 홈·SCR-019 내 농사). 날짜마다 한 일·건너뛴 일·못 한 일을 보여 준다.
// 기록은 오늘 할 일 체크로 쌓인다 (REQ-AGT-004). 서버가 기록 있는 날만 주므로 나머지 칸은 비어 있다.
// 홈에서는 팝업(TodayTodos)으로 띄운다. 제목 줄 오른쪽 끝에 #actions 슬롯(닫기 버튼 등)을 둘 수 있다
const props = defineProps({ farmId: { type: Number, required: true } })

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토']
const titleId = `log-title-${Math.random().toString(36).slice(2, 8)}`
const month = ref('') // 'YYYY-MM'. 처음엔 비워 두고 서버의 이번 달을 따른다
const today = ref('')
const days = ref(null) // { 'YYYY-MM-DD': { done, skipped, missed, open } } · null = 불러오는 중
const failed = ref(false)
const selected = ref('')
let seq = 0

async function load() {
  const mySeq = ++seq
  days.value = null
  failed.value = false
  try {
    const res = await fetchFarmLog(props.farmId, month.value)
    if (mySeq !== seq) return
    month.value = res.data.month
    today.value = res.meta.today
    days.value = Object.fromEntries(res.data.days.map((d) => [d.date, d]))
    if (!selected.value.startsWith(month.value)) {
      selected.value = today.value.startsWith(month.value) ? today.value : (res.data.days.at(-1)?.date ?? '')
    }
  } catch {
    if (mySeq === seq) failed.value = true
  }
}
watch(() => props.farmId, () => { month.value = ''; selected.value = ''; load() }, { immediate: true })

function move(delta) {
  month.value = shiftMonth(month.value, delta)
  load()
}

const weeks = computed(() => (month.value ? monthGrid(month.value) : []))
const picked = computed(() => days.value?.[selected.value] ?? null)

function counts(d) {
  const e = days.value?.[d]
  if (!e) return null
  return { done: e.done.length, missed: e.missed.length + e.skipped.length, open: e.open.length }
}
function dayLabel(d) {
  const c = counts(d)
  if (!c) return longDate(d)
  const parts = [c.done && `한 일 ${c.done}개`, c.missed && `못 한 일 ${c.missed}개`, c.open && `남은 일 ${c.open}개`]
  return `${longDate(d)} ${parts.filter(Boolean).join(', ')}`
}
function dayNum(d) {
  return Number(d.slice(8))
}
function longDate(d) {
  const [, m, day] = d.split('-').map(Number)
  return `${m}월 ${day}일`
}
</script>

<template>
  <section class="card block" :aria-labelledby="titleId">
    <div class="head">
      <h2 :id="titleId" class="card-title">농사 일지</h2>
      <div v-if="month" class="nav">
        <button type="button" class="link" aria-label="이전 달" @click="move(-1)">‹</button>
        <span class="month">{{ monthLabel(month) }}</span>
        <button type="button" class="link" aria-label="다음 달" @click="move(1)">›</button>
        <slot name="actions" />
      </div>
    </div>
    <p v-if="failed" class="error" role="alert">농사 일지를 불러오지 못했습니다.</p>
    <LoadingSpinner v-else-if="!days" label="일지를 불러오는 중…" />
    <template v-else>
      <table class="cal">
        <thead>
          <tr><th v-for="w in WEEKDAYS" :key="w" scope="col">{{ w }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="(week, i) in weeks" :key="i">
            <td v-for="(d, j) in week" :key="j">
              <button
                v-if="d"
                type="button"
                class="day"
                :class="{ today: d === today, selected: d === selected, has: counts(d) }"
                :aria-pressed="d === selected"
                :aria-label="dayLabel(d)"
                @click="selected = d"
              >
                <span class="num">{{ dayNum(d) }}</span>
                <span v-if="counts(d)" class="marks">
                  <span v-if="counts(d).done" class="mark done">{{ counts(d).done }}</span>
                  <span v-if="counts(d).missed" class="mark missed">{{ counts(d).missed }}</span>
                  <span v-if="counts(d).open" class="mark open">{{ counts(d).open }}</span>
                </span>
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="legend">
        <span class="mark done" aria-hidden="true"></span> 한 일 <span class="mark missed" aria-hidden="true"></span> 못 한 일·건너뜀
        <span class="mark open" aria-hidden="true"></span> 오늘 남은 일
      </p>

      <div v-if="selected" class="detail">
        <h3>{{ longDate(selected) }}</h3>
        <p v-if="!picked" class="hint">이날은 기록이 없습니다.</p>
        <template v-else>
          <ul class="items">
            <li v-for="(t, i) in picked.done" :key="`d${i}`"><span class="tag done">했음</span>{{ t.title }}</li>
            <li v-for="(t, i) in picked.open" :key="`o${i}`"><span class="tag open">아직</span>{{ t.title }}</li>
            <li v-for="(t, i) in picked.missed" :key="`m${i}`">
              <span class="tag missed">{{ t.state === 'POSTPONED' ? '미룸' : '못 함' }}</span>{{ t.title }}
              <span v-if="t.carried" class="sub">다음 날로 넘어감</span>
            </li>
            <li v-for="(t, i) in picked.skipped" :key="`s${i}`"><span class="tag skipped">건너뜀</span>{{ t.title }}</li>
          </ul>
        </template>
      </div>
      <p v-if="!Object.keys(days).length" class="hint">
        이 달에는 기록이 없습니다. 홈의 오늘 할 일을 체크하면 여기에 쌓입니다.
      </p>
    </template>
  </section>
</template>

<style scoped>
.block {
  margin-bottom: var(--space-4);
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.nav {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.nav .link {
  padding: 0 var(--space-2);
  font-size: 1.25rem;
}
.month {
  font-weight: 700;
  color: var(--color-heading);
  font-variant-numeric: tabular-nums;
}
.cal {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
  margin-top: var(--space-3);
}
.cal th {
  padding-bottom: var(--space-1);
  font-size: var(--font-size-sm);
  font-weight: 400;
  color: var(--color-text-muted);
}
.cal td {
  padding: 2px;
  vertical-align: top;
}
.day {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  width: 100%;
  min-height: 3.25rem;
  padding: var(--space-1) 0;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: none;
  font: inherit;
  color: var(--color-text);
  cursor: pointer;
}
.day.has {
  background: var(--color-background-mute);
}
.day.today .num {
  font-weight: 700;
  color: var(--color-primary);
}
.day.selected {
  border-color: var(--color-heading);
}
.num {
  font-size: var(--font-size-sm);
  font-variant-numeric: tabular-nums;
}
.marks {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 2px;
}
.mark {
  min-width: 1.1rem;
  padding: 0 3px;
  border-radius: var(--radius-sm);
  font-size: 0.7rem;
  line-height: 1.1rem;
  text-align: center;
  color: var(--color-on-primary);
}
.mark.done,
.tag.done {
  background: var(--color-primary);
}
.mark.missed,
.tag.missed {
  background: var(--color-danger);
}
.mark.open,
.tag.open {
  background: var(--color-text-muted);
}
.tag.skipped {
  background: var(--color-text-muted);
}
.legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
  margin-top: var(--space-2);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.legend .mark {
  display: inline-block;
  width: 0.75rem;
  min-width: 0;
  height: 0.75rem;
  padding: 0;
}
.detail h3 {
  margin: var(--space-4) 0 var(--space-1);
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-text-muted);
}
.items {
  list-style: none;
  padding: 0;
  margin: 0;
}
.items li {
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--color-border);
}
.tag {
  margin-right: var(--space-2);
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-sm);
  color: var(--color-on-primary);
}
.sub {
  margin-left: var(--space-2);
}
.sub,
.hint {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.link {
  border: 0;
  background: none;
  font: inherit;
  color: var(--color-primary);
  cursor: pointer;
}
</style>

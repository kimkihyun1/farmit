<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import http from '@/api/http'
import { fetchFarms, fetchPlan, fetchRoadmap } from '@/api/myfarm'
import BaseButton from '@/components/common/BaseButton.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import FarmForm from '@/components/myfarm/FarmForm.vue'
import FarmLogCalendar from '@/components/myfarm/FarmLogCalendar.vue'
import { useAuthStore } from '@/stores/auth'
import { PLAN_STATE_LABELS, aheadText, canRecommend, windowText } from '@/utils/myfarm'

// SCR-019 내 농사 (REQ-AGT-001·002·011·012, docs/api.md 2.11).
// 내가 실제로 키우는 품목을 등록하고, 고른 내 농사의 이번 주 계획, 농사 일지 달력과 전체 일정(지금 하는 일·앞으로 할 일)을 본다.
// 추가·수정은 같은 화면의 폼(FarmForm)으로 연다. 저장·삭제 뒤에는 목록을 다시 불러온다.
const MAX_FARMS = 5
const auth = useAuthStore()

const farms = ref([])
const loading = ref(true)
const errorMessage = ref('')
const selectedId = ref(null)
const selected = computed(() => farms.value.find((f) => f.id === selectedId.value) ?? null)

async function loadFarms(selectId = selectedId.value) {
  errorMessage.value = ''
  try {
    farms.value = await fetchFarms()
    selectedId.value = farms.value.some((f) => f.id === selectId) ? selectId : (farms.value[0]?.id ?? null)
  } catch {
    errorMessage.value = '내 농사를 불러오지 못했습니다.'
  } finally {
    loading.value = false
  }
}
onMounted(() => loadFarms())

// ── 전체 일정 (REQ-AGT-002) ───────────────────────────
const roadmap = ref(null) // { data, meta }
const roadmapError = ref(false)
let seq = 0 // 내 농사를 빠르게 바꿔도 마지막 요청 결과만 보여 준다
async function loadRoadmap() {
  const mySeq = ++seq
  roadmap.value = null
  roadmapError.value = false
  if (!selectedId.value) return
  try {
    const res = await fetchRoadmap(selectedId.value)
    if (mySeq === seq) roadmap.value = res
  } catch {
    if (mySeq === seq) roadmapError.value = true
  }
  loadPlan(mySeq)
}

// ── 이번 주 계획 (REQ-AGT-011) ─────────────────────────
// 계획은 홈에서 그 주 첫 오늘 할 일을 만들 때 함께 생긴다. 여기서는 읽기만 한다
const plan = ref(undefined) // undefined = 불러오는 중 · null = 아직 없음 · { ... }
const planError = ref(false)
async function loadPlan(mySeq) {
  plan.value = undefined
  planError.value = false
  if (!selectedId.value) return
  try {
    const res = await fetchPlan(selectedId.value)
    if (mySeq === seq) plan.value = res.data.plan
  } catch {
    if (mySeq === seq) planError.value = true
  }
}
watch(selectedId, loadRoadmap)

// ── 추가·수정 폼 ─────────────────────────────────────
const editing = ref(null) // null = 닫힘 · { farm: null } = 추가 · { farm } = 수정
const items = ref(null) // 폼을 처음 열 때 한 번만 불러온다
const itemsError = ref('')

async function openForm(farm = null) {
  itemsError.value = ''
  if (!farm && !items.value) {
    try {
      items.value = (await http.get('/items')).data.data
    } catch {
      itemsError.value = '품목 목록을 불러오지 못했습니다.'
      return
    }
  }
  editing.value = { farm }
}

async function onSaved(farm) {
  editing.value = null
  await loadFarms(farm.id)
  if (selectedId.value === farm.id) loadRoadmap() // 같은 내 농사를 수정했으면 watch가 돌지 않는다
}
function onDeleted() {
  editing.value = null
  loadFarms()
}

const fmt = (v) => Number(v).toLocaleString('ko-KR', { maximumFractionDigits: 1 })
</script>

<template>
  <section class="myfarm-view">
    <header class="page-head">
      <h1 class="page-title">내 농사</h1>
      <BaseButton v-if="!editing && farms.length && farms.length < MAX_FARMS" variant="primary" @click="openForm()">
        내 농사 추가
      </BaseButton>
    </header>

    <p v-if="itemsError" class="error" role="alert">{{ itemsError }}</p>
    <LoadingSpinner v-if="loading" label="내 농사를 불러오는 중…" />
    <p v-else-if="errorMessage" class="error" role="alert">{{ errorMessage }}</p>

    <template v-else>
      <div v-if="editing" class="card block">
        <FarmForm
          :key="editing.farm?.id ?? 'new'"
          :farm="editing.farm"
          :items="items ?? []"
          :taken-item-ids="farms.map((f) => f.item_id)"
          :default-item-id="auth.user?.interest_items?.[0]?.item_id ?? null"
          @saved="onSaved"
          @deleted="onDeleted"
          @cancel="editing = null"
        />
      </div>

      <EmptyState
        v-if="!farms.length && !editing"
        title="아직 등록한 내 농사가 없습니다"
        description="지금 키우는 품목을 등록하면 처음부터 끝까지 해야 할 일을 순서대로 보여 드려요."
      >
        <BaseButton variant="primary" @click="openForm()">내 농사 추가</BaseButton>
      </EmptyState>

      <template v-if="farms.length">
        <div v-if="farms.length > 1" class="tabs" role="tablist" aria-label="내 농사">
          <button
            v-for="f in farms"
            :key="f.id"
            type="button"
            role="tab"
            :aria-selected="f.id === selectedId"
            :class="{ active: f.id === selectedId }"
            @click="selectedId = f.id"
          >
            {{ f.item_name }}
          </button>
        </div>

        <div v-if="selected" class="card block">
          <div class="card-head">
            <h2 class="card-title">{{ selected.item_name }}</h2>
            <button v-if="!editing" type="button" class="link" @click="openForm(selected)">수정</button>
          </div>
          <dl class="facts">
            <div>
              <dt>지금 단계</dt>
              <dd>{{ selected.stage_label }}</dd>
            </div>
            <div>
              <dt>예상 수확량</dt>
              <dd>{{ selected.expected_volume_kg == null ? '아직 안 넣음' : `${fmt(selected.expected_volume_kg)}kg` }}</dd>
            </div>
          </dl>
          <div class="shortcuts">
            <BaseButton :to="{ name: 'farming', query: { item_id: selected.item_id } }">재배 정보 보기</BaseButton>
            <BaseButton v-if="canRecommend(selected)" :to="{ name: 'recommend', query: { item_id: selected.item_id } }">
              언제·어디에 팔지 보기
            </BaseButton>
          </div>
        </div>

        <section v-if="selected" class="card block" aria-labelledby="plan-title">
          <h2 id="plan-title" class="card-title">이번 주 계획</h2>
          <p v-if="planError" class="error" role="alert">이번 주 계획을 불러오지 못했습니다.</p>
          <LoadingSpinner v-else-if="plan === undefined" label="계획을 불러오는 중…" />
          <p v-else-if="!plan" class="hint">홈에서 오늘 할 일을 만들면 이번 주 계획도 함께 만들어집니다.</p>
          <template v-else>
            <p class="hint">{{ windowText(plan.week_start, plan.week_end) }} · {{ plan.summary }}</p>
            <p v-if="plan.status === 'FALLBACK'" class="hint">
              지금은 자세한 계획을 만들지 못해, 농작업일정에서 바로 확인되는 일만 넣었습니다.
            </p>
            <ul v-if="plan.items.length" class="steps">
              <li v-for="i in plan.items" :key="i.id" :class="{ now: i.state === 'PLANNED' }">
                <span class="task">{{ i.title }}</span>
                <span v-if="PLAN_STATE_LABELS[i.state]" class="badge">{{ PLAN_STATE_LABELS[i.state] }}</span>
                <span v-if="i.carried_count" class="badge">지난주부터</span>
                <span class="period">{{ windowText(i.window_start, i.window_end) }}</span>
              </li>
            </ul>
          </template>
        </section>

        <FarmLogCalendar v-if="selected" :farm-id="selected.id" />

        <section v-if="selected" class="card block" aria-labelledby="roadmap-title">
          <h2 id="roadmap-title" class="card-title">전체 일정</h2>
          <p v-if="roadmapError" class="error" role="alert">일정을 불러오지 못했습니다.</p>
          <LoadingSpinner v-else-if="!roadmap" label="일정을 불러오는 중…" />
          <p v-else-if="!roadmap.data.available" class="hint">{{ roadmap.meta.message }}</p>
          <template v-else>
            <h3>지금 하는 일</h3>
            <ul v-if="roadmap.data.now.length" class="steps">
              <li v-for="(t, i) in roadmap.data.now" :key="`now-${i}`" class="now">
                <span class="task">{{ t.task }}</span>
                <span v-if="t.kind !== '농작업'" class="badge">{{ t.kind }}</span>
                <span class="period">{{ t.period }}</span>
              </li>
            </ul>
            <p v-else class="hint">지금 시기에 정해진 농작업은 없습니다.</p>

            <h3>앞으로 할 일</h3>
            <ol v-if="roadmap.data.upcoming.length" class="steps">
              <li v-for="(t, i) in roadmap.data.upcoming" :key="`up-${i}`">
                <span class="task">{{ t.task }}</span>
                <span class="period">{{ t.period }} · {{ aheadText(t.slots_ahead) }}</span>
              </li>
            </ol>
            <p v-else class="hint">앞으로 1년 안에 시작하는 농작업이 없습니다.</p>

            <p class="source">출처: {{ roadmap.meta.source }} · 품목의 대표 일정이라 지역·품종에 따라 다를 수 있습니다.</p>
          </template>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.block {
  margin-bottom: var(--space-4);
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
  border-bottom: 1px solid var(--color-border);
}
.tabs button {
  padding: var(--space-2) 0;
  border: 0;
  border-bottom: 2px solid transparent;
  background: none;
  font: inherit;
  color: var(--color-text-muted);
  cursor: pointer;
}
.tabs button.active {
  border-bottom-color: var(--color-heading);
  color: var(--color-heading);
  font-weight: 700;
}
.facts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
  margin: var(--space-2) 0 var(--space-4);
}
.facts dt {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.facts dd {
  margin: 0;
  font-weight: 700;
  color: var(--color-heading);
}
.shortcuts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
h3 {
  margin: var(--space-4) 0 var(--space-1);
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-text-muted);
}
.steps {
  list-style: none;
  padding: 0;
  margin: 0;
}
.steps li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-2);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--color-border);
}
.steps li.now .task {
  font-weight: 700;
  color: var(--color-heading);
}
.period {
  margin-left: auto;
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
  font-variant-numeric: tabular-nums;
}
.hint,
.source {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.source {
  margin-top: var(--space-3);
}
.link {
  border: 0;
  background: none;
  font: inherit;
  color: var(--color-primary);
  cursor: pointer;
}
</style>

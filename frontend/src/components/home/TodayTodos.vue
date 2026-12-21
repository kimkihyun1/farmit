<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { createBrief, explainTodo, fetchTodayBriefs, setTodoDone, setTodoState } from '@/api/myfarm'
import BaseButton from '@/components/common/BaseButton.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import FarmLogCalendar from '@/components/myfarm/FarmLogCalendar.vue'
import { useToastStore } from '@/stores/toast'
import { splitCitations } from '@/utils/chat'
import { STATE_LABELS, carryText, sourceLabels, todoProgress, untilText } from '@/utils/myfarm'

// 홈의 "내 농사 오늘 할 일" (REQ-AGT-003·004, docs/api.md 2.11).
// 내 농사마다 에이전트가 만든 할 일을 이유·근거와 함께 보여 주고 체크한다.
// 오늘 것이 아직 없으면(아침 배치 전, 오늘 등록) 그 자리에서 한 번 만든다. 회원에게만 쓴다.
// 지난날 못 한 일은 넘어와 "어제 하셨나요?"·"미룰까요/건너뛸까요?"를 묻는다 (REQ-AGT-010). 끝냄·건너뜀은 농사 일지에 남는다.
// 할 일의 "어떻게 하나요?"를 누르면 재배 자료에서 찾은 방법 설명을 그 아래에 펼친다 (REQ-AGT-006).
// 제목 줄의 달력 버튼은 고른 내 농사의 농사 일지 달력을 팝업(<dialog>)으로 띄운다 (REQ-AGT-012).
const toast = useToastStore()

const rows = ref(null) // [{ farm, brief }] · null = 불러오는 중
const disclaimer = ref('')
const today = ref('') // 한국 날짜 YYYY-MM-DD (권장 시기 "오늘까지" 표시용)
const failed = ref(false)
const making = ref(new Set()) // 지금 만들고 있는 내 농사 id
const selectedId = ref(null)

const selected = computed(() => rows.value?.find((r) => r.farm.id === selectedId.value) ?? rows.value?.[0] ?? null)

async function make(row) {
  making.value = new Set(making.value).add(row.farm.id)
  try {
    row.brief = await createBrief(row.farm.id)
  } catch {
    row.error = true
  } finally {
    const next = new Set(making.value)
    next.delete(row.farm.id)
    making.value = next
  }
}

async function load() {
  failed.value = false
  try {
    const res = await fetchTodayBriefs()
    rows.value = res.data
    disclaimer.value = res.meta.disclaimer
    today.value = res.meta.today
    selectedId.value = res.data[0]?.farm.id ?? null
    // 오늘 것이 없는 내 농사는 한 번씩 만든다 (서버가 하루 한 번으로 막는다)
    res.data.filter((r) => !r.brief).forEach((r) => make(r))
  } catch {
    failed.value = true
    rows.value = []
  }
}

async function toggle(todo) {
  const done = !todo.done
  todo.done = done // 바로 반영하고, 실패하면 되돌린다
  try {
    Object.assign(todo, await setTodoDone(todo.id, done))
  } catch {
    todo.done = !done
    toast.show('체크를 저장하지 못했습니다. 잠시 후 다시 해 주세요.')
  }
}

// 했어요 · 내일로 미루기 · 건너뛰기 · 되돌리기
async function changeState(todo, state) {
  try {
    Object.assign(todo, await setTodoState(todo.id, state))
  } catch {
    toast.show('저장하지 못했습니다. 잠시 후 다시 해 주세요.')
  }
}

// 방법 설명 펼치기·접기. 처음 펼칠 때 한 번만 받아 온다 (하루 질문 한도 1회를 쓴다)
async function toggleHow(todo) {
  if (todo.how) {
    todo.how.open = !todo.how.open
    if (!todo.how.open || todo.how.data || todo.how.loading) return
  } else {
    todo.how = { open: true, loading: false, data: null, error: '' }
  }
  const how = todo.how
  how.loading = true
  how.error = ''
  try {
    how.data = await explainTodo(todo.id)
  } catch (e) {
    how.error = e.response?.data?.error?.message ?? '설명을 불러오지 못했습니다. 잠시 후 다시 해 주세요.'
  } finally {
    how.loading = false
  }
}

// ── 농사 일지 달력 팝업 (REQ-AGT-012) ── 열 때마다 달력을 새로 붙여 방금 체크한 것까지 읽는다
const logDialog = ref(null)
const logOpen = ref(false)
async function openLog() {
  logOpen.value = true
  await nextTick()
  logDialog.value.showModal()
}
function onLogClose() {
  logOpen.value = false
}
function onLogBackdrop(e) {
  if (e.target === logDialog.value) logDialog.value.close() // 바깥(어두운 곳)을 누르면 닫는다
}

onMounted(load)
</script>

<template>
  <section class="card today-todos" aria-labelledby="today-todos-title">
    <header class="head">
      <h2 id="today-todos-title" class="title">내 농사 오늘 할 일</h2>
      <div class="head-right">
        <button v-if="selected" type="button" class="log-btn" aria-haspopup="dialog" @click="openLog">
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor"
               stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <rect x="3" y="5" width="18" height="16" rx="2" />
            <path d="M3 10h18M8 3v4M16 3v4" />
          </svg>
          농사 일지
        </button>
        <span v-if="selected?.brief" class="progress">{{ todoProgress(selected.brief.todos) }}</span>
      </div>
    </header>

    <dialog ref="logDialog" class="log-dialog" aria-label="농사 일지 달력" @close="onLogClose" @click="onLogBackdrop">
      <FarmLogCalendar v-if="logOpen && selected" :farm-id="selected.farm.id">
        <template #actions>
          <button type="button" class="log-close" aria-label="닫기" @click="logDialog.close()">✕</button>
        </template>
      </FarmLogCalendar>
    </dialog>

    <LoadingSpinner v-if="rows === null" label="오늘 할 일을 불러오는 중…" />
    <p v-else-if="failed" class="hint" role="alert">
      오늘 할 일을 불러오지 못했습니다. <button type="button" class="link" @click="load">다시 시도</button>
    </p>

    <!-- 내 농사가 없는 회원: 등록 안내 -->
    <div v-else-if="!rows.length" class="invite">
      <p class="hint">키우는 품목을 등록하면 날씨·가격·농사 일정을 보고 매일 할 일을 정리해 드립니다.</p>
      <BaseButton :to="{ name: 'myfarm' }" variant="primary">내 농사 등록</BaseButton>
    </div>

    <template v-else>
      <div v-if="rows.length > 1" class="tabs" role="tablist" aria-label="내 농사">
        <button
          v-for="r in rows"
          :key="r.farm.id"
          type="button"
          role="tab"
          :aria-selected="r.farm.id === selected.farm.id"
          :class="{ active: r.farm.id === selected.farm.id }"
          @click="selectedId = r.farm.id"
        >
          {{ r.farm.item_name }}
        </button>
      </div>

      <LoadingSpinner
        v-if="making.has(selected.farm.id)"
        :label="`${selected.farm.item_name}의 오늘 할 일을 정리하는 중… (10초쯤 걸려요)`"
      />
      <p v-else-if="!selected.brief" class="hint" role="alert">
        오늘 할 일을 만들지 못했습니다.
        <button type="button" class="link" @click="make(selected)">다시 시도</button>
      </p>
      <template v-else>
        <p class="summary">
          <strong>{{ selected.farm.item_name }} · {{ selected.farm.stage_label }}</strong>
          {{ selected.brief.summary }}
        </p>
        <p v-if="selected.brief.status === 'FALLBACK'" class="hint">
          지금은 자세한 정리를 만들지 못해, 자료에서 바로 확인되는 일만 보여 드립니다.
        </p>

        <ul v-if="selected.brief.todos.length" class="todos">
          <li v-for="t in selected.brief.todos" :key="t.id" :class="{ done: t.done, aside: STATE_LABELS[t.state] }">
            <label class="check">
              <input type="checkbox" :checked="t.done" @change="toggle(t)" />
              <span class="todo-title">{{ t.title }}</span>
              <span v-if="carryText(t.carry_count) && !t.done" class="badge">{{ carryText(t.carry_count) }}</span>
              <span v-if="untilText(t.window_end, today) && t.state === 'OPEN'" class="badge" title="이번 주 계획의 권장 시기">
                {{ untilText(t.window_end, today) }}
              </span>
            </label>
            <p v-if="STATE_LABELS[t.state]" class="ask">
              {{ STATE_LABELS[t.state] }}
              <button type="button" class="link" @click="changeState(t, 'OPEN')">되돌리기</button>
            </p>
            <p v-else-if="t.prompt === 'ASK_DONE'" class="ask">
              어제 이미 하셨나요?
              <button type="button" class="link" @click="changeState(t, 'DONE')">했어요</button>
            </p>
            <p v-else-if="t.prompt === 'CONFIRM'" class="ask">
              며칠째 못 하셨네요. 어떻게 할까요?
              <button type="button" class="link" @click="changeState(t, 'DONE')">했어요</button>
              <button type="button" class="link" @click="changeState(t, 'POSTPONED')">내일로 미루기</button>
              <button type="button" class="link" @click="changeState(t, 'SKIPPED')">건너뛰기</button>
            </p>
            <p class="reason">{{ t.reason }}</p>
            <p class="sources">
              근거:
              <template v-for="(s, i) in sourceLabels(t.sources)" :key="s.label">
                <a v-if="s.url" :href="s.url" target="_blank" rel="noopener noreferrer" :title="s.title">{{ s.label }}</a>
                <span v-else :title="s.title">{{ s.label }}</span>{{ i < sourceLabels(t.sources).length - 1 ? ' · ' : '' }}
              </template>
            </p>
            <button type="button" class="link how-toggle" :aria-expanded="!!t.how?.open" @click="toggleHow(t)">
              {{ t.how?.open ? '설명 접기' : '어떻게 하나요?' }}
            </button>
            <div v-if="t.how?.open" class="how">
              <LoadingSpinner v-if="t.how.loading" size="sm" label="재배 자료에서 방법을 찾는 중… (10초쯤 걸려요)" />
              <p v-else-if="t.how.error" class="hint" role="alert">{{ t.how.error }}</p>
              <template v-else-if="t.how.data">
                <p v-if="!t.how.data.explanation" class="hint">{{ t.how.data.message }}</p>
                <template v-else>
                  <p class="how-text">
                    <template v-for="(p, j) in splitCitations(t.how.data.explanation)" :key="j">
                      <sup v-if="p.type === 'cite'" class="cite">{{ p.n }}</sup>
                      <template v-else>{{ p.value }}</template>
                    </template>
                  </p>
                  <dl v-if="t.how.data.terms.length" class="terms">
                    <template v-for="term in t.how.data.terms" :key="term.term">
                      <dt>{{ term.term }}</dt>
                      <dd>
                        {{ term.definition }}
                        <span class="term-source">({{ term.source }})</span>
                      </dd>
                    </template>
                  </dl>
                  <ol class="how-sources">
                    <li v-for="s in t.how.data.sources" :key="s.n">
                      <span class="cite">{{ s.n }}</span>
                      <a v-if="s.url" :href="s.url" target="_blank" rel="noopener noreferrer">{{ s.title }}</a>
                      <span v-else>{{ s.title }}</span>
                      <span class="term-source"> · {{ s.source_label }}</span>
                    </li>
                  </ol>
                </template>
              </template>
            </div>
          </li>
        </ul>

        <p class="foot">
          <RouterLink :to="{ name: 'myfarm' }">전체 일정 보기 ›</RouterLink>
          <span class="disclaimer">{{ disclaimer }}</span>
        </p>
      </template>
    </template>
  </section>
</template>

<style scoped>
.today-todos {
  margin-bottom: var(--space-4);
}
.head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}
.title {
  margin: 0;
  font-size: var(--font-size-lg);
  color: var(--color-heading);
}
.head-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2) var(--space-3);
}
.log-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  font: inherit;
  font-size: var(--font-size-sm);
  color: var(--color-heading);
  cursor: pointer;
}
.log-btn:hover {
  background: var(--color-background-mute);
}
.log-dialog {
  width: min(640px, calc(100vw - 32px));
  margin: auto; /* 전역 초기화가 dialog의 가운데 정렬(margin: auto)을 지운다 */
  max-height: calc(100vh - 48px);
  padding: 0;
  border: 0;
  border-radius: var(--radius-lg);
  background: var(--color-background);
  overflow: auto;
}
.log-dialog::backdrop {
  background: rgb(0 0 0 / 0.4);
}
.log-dialog :deep(.block) {
  margin-bottom: 0;
  box-shadow: none;
}
.log-close {
  margin-left: var(--space-2);
  padding: 0 var(--space-2);
  border: 0;
  background: none;
  font: inherit;
  font-size: 1.1rem;
  color: var(--color-text-muted);
  cursor: pointer;
}
.progress,
.hint,
.sources,
.disclaimer {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.invite {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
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
.summary {
  margin: 0 0 var(--space-3);
}
.summary strong {
  display: block;
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.todos {
  margin: 0;
  padding: 0;
  list-style: none;
}
.todos li {
  padding: var(--space-3) 0;
  border-top: 1px solid var(--color-border);
}
.check {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  cursor: pointer;
}
.check input {
  flex: none;
  width: 1.15rem;
  height: 1.15rem;
  margin-top: 0.2em;
}
.todo-title {
  font-weight: 700;
  color: var(--color-heading);
}
.done .todo-title {
  font-weight: 400;
  color: var(--color-text-muted);
  text-decoration: line-through;
}
.badge {
  flex: none;
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--color-background-mute);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.ask {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.aside .todo-title,
.aside .reason {
  color: var(--color-text-muted);
}
.reason,
.sources,
.ask,
.how-toggle,
.how {
  margin: var(--space-1) 0 0 calc(1.15rem + var(--space-2));
}
.how-toggle {
  display: block;
  font-size: var(--font-size-sm);
}
.how {
  padding: var(--space-3);
  border-radius: var(--radius);
  background: var(--color-background-soft);
}
.how-text {
  margin: 0;
  white-space: pre-line;
}
.cite {
  display: inline-block;
  min-width: 1.4em;
  padding: 0 3px;
  margin: 0 1px;
  border-radius: var(--radius-sm);
  background: var(--color-background-mute);
  color: var(--color-primary);
  font-size: 0.75em;
  font-weight: 700;
  text-align: center;
}
.terms {
  margin: var(--space-3) 0 0;
  font-size: var(--font-size-sm);
}
.terms dt {
  font-weight: 700;
  color: var(--color-heading);
}
.terms dd {
  margin: 0 0 var(--space-2);
}
.term-source {
  color: var(--color-text-muted);
}
.how-sources {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: var(--space-3) 0 0;
  padding: var(--space-2) 0 0;
  border-top: 1px solid var(--color-border);
  list-style: none;
  font-size: var(--font-size-sm);
}
.sources a,
.how-sources a {
  color: var(--color-primary);
}
.done .reason {
  color: var(--color-text-muted);
}
.foot {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin: var(--space-3) 0 0;
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border);
}
.link {
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  color: var(--color-primary);
  text-decoration: underline;
  cursor: pointer;
}
</style>

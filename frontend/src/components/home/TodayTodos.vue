<script setup>
import { computed, onMounted, ref } from 'vue'
import { createBrief, fetchTodayBriefs, setTodoDone } from '@/api/myfarm'
import BaseButton from '@/components/common/BaseButton.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { useToastStore } from '@/stores/toast'
import { sourceLabels, todoProgress } from '@/utils/myfarm'

// 홈의 "내 농사 오늘 할 일" (REQ-AGT-003·004, docs/api.md 2.11).
// 내 농사마다 에이전트가 만든 할 일을 이유·근거와 함께 보여 주고 체크한다.
// 오늘 것이 아직 없으면(아침 배치 전, 오늘 등록) 그 자리에서 한 번 만든다. 회원에게만 쓴다.
const toast = useToastStore()

const rows = ref(null) // [{ farm, brief }] · null = 불러오는 중
const disclaimer = ref('')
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

onMounted(load)
</script>

<template>
  <section class="card today-todos" aria-labelledby="today-todos-title">
    <header class="head">
      <h2 id="today-todos-title" class="title">내 농사 오늘 할 일</h2>
      <span v-if="selected?.brief" class="progress">{{ todoProgress(selected.brief.todos) }}</span>
    </header>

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
          <li v-for="t in selected.brief.todos" :key="t.id" :class="{ done: t.done }">
            <label class="check">
              <input type="checkbox" :checked="t.done" @change="toggle(t)" />
              <span class="todo-title">{{ t.title }}</span>
            </label>
            <p class="reason">{{ t.reason }}</p>
            <p class="sources">
              근거:
              <template v-for="(s, i) in sourceLabels(t.sources)" :key="s.label">
                <a v-if="s.url" :href="s.url" target="_blank" rel="noopener noreferrer" :title="s.title">{{ s.label }}</a>
                <span v-else :title="s.title">{{ s.label }}</span>{{ i < sourceLabels(t.sources).length - 1 ? ' · ' : '' }}
              </template>
            </p>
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
.reason,
.sources {
  margin: var(--space-1) 0 0 calc(1.15rem + var(--space-2));
}
.sources a {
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

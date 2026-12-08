<script setup>
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { fetchAlerts } from '@/api/alerts'
import BaseButton from '@/components/common/BaseButton.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { useAlertStore } from '@/stores/alerts'
import { formatKstDateTime } from '@/utils/dates'
import { ALERT_TYPES, alertTypeLabel, regionText } from '@/utils/alerts'

// SCR-008 알림 목록 (REQ-ALT-001·003~006, docs/api.md 2.4 GET /api/alerts).
// - "안 읽은 것만"은 서버 필터(unread=true)라 바꾸면 처음부터 다시 불러온다.
// - 유형 필터는 API에 없어서 불러온 목록 안에서 거른다. 그래서 "더 보기"로 이어 붙이는 방식으로 쌓는다
//   (페이지 번호 방식이면 한 페이지 안에서만 걸러져 유형별 건수가 페이지마다 들쭉날쭉해진다).
// - 목표가격 알림 설정(POST /api/price-alerts)은 12월 선택 기능이라 이 카드에서 만들지 않는다.
const SIZE = 20
const alertStore = useAlertStore()

const unreadOnly = ref(false)
const type = ref('') // '' = 전체
const rows = ref([])
const total = ref(0)
const page = ref(0) // 마지막으로 불러온 페이지
const loading = ref(false)
const errorMessage = ref('')

let seq = 0 // 필터를 빠르게 바꿔도 마지막 요청 결과만 쓴다
async function load(reset) {
  const mySeq = ++seq
  const next = reset ? 1 : page.value + 1
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await fetchAlerts({ unread: unreadOnly.value, page: next, size: SIZE })
    if (mySeq !== seq) return
    rows.value = reset ? res.data : [...rows.value, ...res.data]
    total.value = res.meta.total
    page.value = next
    if (unreadOnly.value) alertStore.unreadCount = res.meta.total // 목록이 더 최신이면 아이콘 숫자도 맞춘다
  } catch (e) {
    if (mySeq !== seq) return
    if (reset) rows.value = []
    // 401은 인터셉터가 로그인 화면으로 보낸다. 5xx·네트워크는 토스트가 뜨므로 짧게만
    errorMessage.value =
      e.apiError?.status < 500 && e.apiError?.message ? e.apiError.message : '알림을 불러오지 못했습니다.'
  } finally {
    if (mySeq === seq) loading.value = false
  }
}

watch(unreadOnly, () => load(true), { immediate: true })

const visible = computed(() => (type.value ? rows.value.filter((r) => r.event_type === type.value) : rows.value))
const hasMore = computed(() => rows.value.length < total.value)
const emptyText = computed(() => {
  if (type.value) return `불러온 알림 중 ${alertTypeLabel(type.value)} 알림이 없습니다`
  return unreadOnly.value ? '안 읽은 알림이 없습니다' : '아직 받은 알림이 없습니다'
})
</script>

<template>
  <section class="alert-list">
    <!-- 제목 줄: 제목 + 안 읽은 수 (상단 알림 아이콘과 같은 값, 모르면 숨긴다) -->
    <header class="page-head">
      <h1 class="page-title">알림</h1>
      <p v-if="alertStore.unreadCount != null" class="muted">안 읽은 알림 {{ alertStore.unreadCount }}건</p>
    </header>

    <!-- 목록 카드: 머리말에 종류 칩·안 읽은 것만, 그 아래 목록 -->
    <div class="card list-card">
      <header class="card-head">
        <div class="chips" role="radiogroup" aria-label="알림 유형">
          <label :class="{ active: type === '' }">
            <input v-model="type" type="radio" name="type" value="" />
            전체
          </label>
          <label v-for="t in ALERT_TYPES" :key="t.value" :class="{ active: type === t.value }">
            <input v-model="type" type="radio" name="type" :value="t.value" />
            {{ t.label }}
          </label>
        </div>
        <label class="toggle">
          <input v-model="unreadOnly" type="checkbox" />
          안 읽은 것만
        </label>
      </header>

      <LoadingSpinner v-if="loading && !rows.length" label="알림을 불러오는 중…" />
      <div v-else-if="errorMessage && !rows.length" class="state" role="alert">
        <p class="error">{{ errorMessage }}</p>
        <BaseButton @click="load(true)">다시 시도</BaseButton>
      </div>
      <EmptyState
        v-else-if="!visible.length"
        :title="emptyText"
        description="관심 지역에 기상특보가 나오거나 관심 품목의 수입량·병해충이 크게 늘면 알려 드립니다."
      >
        <BaseButton v-if="hasMore" :disabled="loading" @click="load(false)">더 불러오기</BaseButton>
      </EmptyState>
      <ul v-else class="list">
        <li v-for="a in visible" :key="a.id">
          <RouterLink :to="{ name: 'alert-detail', params: { id: a.id } }" class="row" :class="{ unread: !a.is_read }">
            <span class="dot" aria-hidden="true"></span>
            <span class="body">
              <span class="meta">
                <span class="badge" :class="a.event_type">{{ alertTypeLabel(a.event_type) }}</span>
                <span>{{ regionText(a) }}</span>
                <time :datetime="a.occurred_at">{{ formatKstDateTime(a.occurred_at) }}</time>
              </span>
              <span class="title">{{ a.title }}</span>
            </span>
            <span class="sr-only">{{ a.is_read ? '읽음' : '안 읽음' }}</span>
          </RouterLink>
        </li>
      </ul>
    </div>

    <p v-if="errorMessage && rows.length" class="error" role="alert">{{ errorMessage }}</p>
    <div v-if="hasMore && visible.length" class="more">
      <BaseButton :disabled="loading" @click="load(false)">
        {{ loading ? '불러오는 중…' : `더 보기 (${rows.length} / ${total})` }}
      </BaseButton>
    </div>
  </section>
</template>

<style scoped>
/* 목록 카드: 줄이 카드 끝까지 닿게 카드 안쪽 여백을 없애고, 머리말·상태 문구에만 여백을 준다 */
.list-card {
  padding: 0;
  overflow: hidden;
}
.card-head {
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  margin-bottom: 0;
  padding: var(--space-4);
}
.list-card > .state {
  padding: 0 var(--space-4) var(--space-4);
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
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
.chips label:has(input:focus-visible),
.toggle:has(input:focus-visible) {
  box-shadow: var(--focus-ring);
}
.chips input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--font-size-sm);
  cursor: pointer;
}
.list {
  list-style: none;
  padding: 0;
}
/* 머리말과 첫 줄 사이에도 가는 선을 둔다 */
.list li {
  border-top: 1px solid var(--color-border);
}
.row {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  color: var(--color-text);
  text-decoration: none;
}
.row:hover {
  background: var(--color-background-soft);
}
.dot {
  flex: none;
  width: 8px;
  height: 8px;
  margin-top: var(--space-2);
  border-radius: 50%;
}
.row.unread .dot {
  background: var(--color-primary);
}
.row.unread .title {
  font-weight: 700;
  color: var(--color-heading);
}
.body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
/* 종류 배지는 전역 .badge. 기상특보(WARNING)만 위험 색 (전역 .badge--danger와 같은 토큰) */
.badge.WARNING {
  background: var(--color-danger-soft);
  color: var(--color-danger);
}
.title {
  overflow-wrap: anywhere;
}
.more {
  display: flex;
  justify-content: center;
  margin-top: var(--space-3);
}
</style>

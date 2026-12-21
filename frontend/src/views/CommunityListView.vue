<script setup>
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { fetchPosts } from '@/api/community'
import BaseButton from '@/components/common/BaseButton.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { BOARDS, statusClass } from '@/constants/community'
import { formatKstDateTime } from '@/utils/dates'
import { boardRoute, pageCount, pageFromQuery, pageWindow } from '@/utils/community'

// SCR-020 커뮤니티 글 목록 (REQ-COM-001, 004, docs/api.md 2.12 GET /api/community/posts).
// 자유·건의사항이 같은 화면이고 board만 다르다. 쪽 번호는 주소(?page=)에 실어 상세에서 뒤로 오면 그 쪽으로 돌아온다.
// 글쓰기는 회원 전용 라우트라, 비회원이 누르면 가드가 '로그인 필요' 안내로 보낸다(로그인 뒤 글쓰기로 돌아옴).
const props = defineProps({ board: { type: String, required: true } })
const SIZE = 20
const route = useRoute()
const router = useRouter()

const info = computed(() => BOARDS[props.board])
const page = computed(() => pageFromQuery(route.query.page))
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
const pages = computed(() => pageCount(total.value, SIZE))

let seq = 0 // 쪽을 빠르게 바꿔도 마지막 요청 결과만 쓴다
async function load() {
  const mySeq = ++seq
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await fetchPosts({ board: props.board, page: page.value, size: SIZE })
    if (mySeq !== seq) return
    rows.value = res.data
    total.value = res.meta.total
  } catch (e) {
    if (mySeq !== seq) return
    rows.value = []
    errorMessage.value =
      e.apiError?.status < 500 && e.apiError?.message ? e.apiError.message : '글 목록을 불러오지 못했습니다.'
  } finally {
    if (mySeq === seq) loading.value = false
  }
}

watch(() => [props.board, page.value], load, { immediate: true })

function goPage(n) {
  router.push({ query: n > 1 ? { page: n } : {} })
}
</script>

<template>
  <section class="community-list">
    <header class="page-head">
      <h1 class="page-title">{{ info.title }}</h1>
      <BaseButton variant="primary" :to="{ name: boardRoute(board, 'write') }">글쓰기</BaseButton>
    </header>
    <p class="muted lead">{{ info.description }}</p>

    <div class="card list-card">
      <LoadingSpinner v-if="loading && !rows.length" label="글 목록을 불러오는 중…" />
      <div v-else-if="errorMessage" class="state pad" role="alert">
        <p class="error">{{ errorMessage }}</p>
        <BaseButton @click="load">다시 시도</BaseButton>
      </div>
      <EmptyState
        v-else-if="!rows.length"
        :title="page > 1 ? '이 쪽에는 글이 없습니다' : '아직 글이 없습니다'"
        description="첫 글을 남겨 보세요."
      >
        <BaseButton v-if="page > 1" @click="goPage(1)">첫 쪽으로</BaseButton>
      </EmptyState>
      <ul v-else class="list">
        <li v-for="p in rows" :key="p.id">
          <RouterLink :to="{ name: boardRoute(board, 'post'), params: { id: p.id } }" class="row">
            <span class="title">
              <span v-if="p.status" :class="statusClass(p.status)">{{ p.status_label }}</span>
              {{ p.title }}
              <span v-if="p.comment_count" class="count" :aria-label="`댓글 ${p.comment_count}개`">
                [{{ p.comment_count }}]
              </span>
            </span>
            <span class="meta">
              <span>{{ p.author }}</span>
              <time :datetime="p.created_at">{{ formatKstDateTime(p.created_at) }}</time>
              <span v-if="p.has_answer" class="answered">운영자 답변</span>
            </span>
          </RouterLink>
        </li>
      </ul>
    </div>

    <nav v-if="pages > 1" class="pager" aria-label="쪽 이동">
      <button type="button" :disabled="page <= 1" aria-label="이전 쪽" @click="goPage(page - 1)">‹</button>
      <button
        v-for="n in pageWindow(page, pages)"
        :key="n"
        type="button"
        :class="{ active: n === page }"
        :aria-current="n === page ? 'page' : undefined"
        @click="goPage(n)"
      >
        {{ n }}
      </button>
      <button type="button" :disabled="page >= pages" aria-label="다음 쪽" @click="goPage(page + 1)">›</button>
    </nav>
  </section>
</template>

<style scoped>
.lead {
  margin: calc(-1 * var(--space-2)) 0 var(--space-4);
  font-size: var(--font-size-sm);
}
/* 목록 카드: 줄이 카드 끝까지 닿게 안쪽 여백을 없앤다 (알림 목록과 같은 모양) */
.list-card {
  padding: 0;
  overflow: hidden;
}
.pad {
  padding: var(--space-4);
}
.list {
  list-style: none;
  padding: 0;
}
.list li + li {
  border-top: 1px solid var(--color-border);
}
.row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-3) var(--space-4);
  color: var(--color-text);
  text-decoration: none;
}
.row:hover {
  background: var(--color-background-soft);
}
.title {
  color: var(--color-heading);
  font-weight: 500;
  overflow-wrap: anywhere;
}
.title .badge {
  margin-right: var(--space-1);
  vertical-align: 1px;
}
.count {
  color: var(--color-primary);
  font-size: var(--font-size-sm);
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.answered {
  color: var(--color-primary);
}
.pager {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin-top: var(--space-4);
}
.pager button {
  min-width: 36px;
  height: 36px;
  padding: 0 var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-background);
  color: var(--color-text);
  cursor: pointer;
}
.pager button.active {
  background: var(--color-heading);
  border-color: var(--color-heading);
  color: var(--color-background);
  font-weight: 700;
}
.pager button:disabled {
  opacity: 0.4;
  cursor: default;
}
</style>

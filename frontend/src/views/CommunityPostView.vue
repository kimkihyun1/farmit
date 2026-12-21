<script setup>
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { answerPost, createComment, deleteComment, deletePost, fetchPost } from '@/api/community'
import { fieldErrors } from '@/api/interceptors'
import BaseButton from '@/components/common/BaseButton.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { BOARDS, LIMITS, STATUSES, statusClass } from '@/constants/community'
import { useAuthStore } from '@/stores/auth'
import { formatKstDateTime } from '@/utils/dates'
import { boardRoute, isEdited } from '@/utils/community'

// SCR-021 글 상세 (REQ-COM-001~004, docs/api.md 2.12). 비회원도 읽는다.
// 수정·삭제 버튼은 서버가 준 is_mine·can_delete로, 관리자 답변 칸은 can_answer로 보일지 정한다(서버도 같은 규칙으로 막는다).
const props = defineProps({
  board: { type: String, required: true },
  id: { type: Number, required: true },
})
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const info = computed(() => BOARDS[props.board])
const post = ref(null)
const loading = ref(false)
const errorMessage = ref('')
const actionError = ref('')

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchPost(props.id)
    if (data.board !== props.board) {
      // 다른 게시판 주소로 들어오면 그 글의 게시판 주소로 바꾼다 (메뉴 표시가 맞게)
      router.replace({ name: boardRoute(data.board, 'post'), params: { id: data.id } })
      return
    }
    post.value = data
    answerForm.value = { status: data.status, answer: data.answer ?? '' }
  } catch (e) {
    post.value = null
    errorMessage.value = e.apiError?.status === 404 ? '없거나 지워진 글입니다.' : '글을 불러오지 못했습니다.'
  } finally {
    loading.value = false
  }
}
watch(() => props.id, load, { immediate: true })

async function removePost() {
  if (!window.confirm('이 글을 삭제할까요? 댓글도 함께 지워지고 되돌릴 수 없습니다.')) return
  actionError.value = ''
  try {
    await deletePost(props.id)
    router.replace({ name: boardRoute(props.board) })
  } catch (e) {
    actionError.value = e.apiError?.message || '삭제하지 못했습니다.'
  }
}

// 댓글 (REQ-COM-003)
const comment = ref('')
const commentError = ref('')
const commenting = ref(false)
async function addComment() {
  commentError.value = ''
  if (!comment.value.trim()) {
    commentError.value = '댓글을 입력해 주세요.'
    return
  }
  commenting.value = true
  try {
    const c = await createComment(props.id, comment.value)
    post.value.comments.push(c)
    comment.value = ''
  } catch (e) {
    commentError.value = fieldErrors(e).content?.[0] || e.apiError?.message || '댓글을 올리지 못했습니다.'
  } finally {
    commenting.value = false
  }
}
async function removeComment(c) {
  if (!window.confirm('이 댓글을 삭제할까요?')) return
  actionError.value = ''
  try {
    await deleteComment(c.id)
    post.value.comments = post.value.comments.filter((x) => x.id !== c.id)
  } catch (e) {
    actionError.value = e.apiError?.message || '댓글을 삭제하지 못했습니다.'
  }
}

// 건의사항 상태·답변 (REQ-COM-004, 관리자만)
const answerForm = ref({ status: null, answer: '' })
const answerSaving = ref(false)
const answerMessage = ref('')
async function saveAnswer() {
  answerSaving.value = true
  answerMessage.value = ''
  try {
    const data = await answerPost(props.id, answerForm.value)
    post.value = data
    answerMessage.value = '저장했습니다.'
  } catch (e) {
    const d = fieldErrors(e)
    answerMessage.value = d.answer?.[0] || d.status?.[0] || e.apiError?.message || '저장하지 못했습니다.'
  } finally {
    answerSaving.value = false
  }
}
</script>

<template>
  <section class="community-post">
    <p class="back">
      <RouterLink :to="{ name: boardRoute(board) }">‹ {{ info.title }}</RouterLink>
    </p>

    <LoadingSpinner v-if="loading && !post" label="글을 불러오는 중…" />
    <div v-else-if="errorMessage" class="card state" role="alert">
      <p class="error">{{ errorMessage }}</p>
      <BaseButton :to="{ name: boardRoute(board) }">목록으로</BaseButton>
    </div>

    <template v-else-if="post">
      <article class="card">
        <header class="post-head">
          <h1 class="post-title">
            <span v-if="post.status" :class="statusClass(post.status)">{{ post.status_label }}</span>
            {{ post.title }}
          </h1>
          <p class="meta">
            <span>{{ post.author }}</span>
            <time :datetime="post.created_at">{{ formatKstDateTime(post.created_at) }}</time>
            <span v-if="isEdited(post)">수정됨</span>
          </p>
        </header>
        <p class="content">{{ post.content }}</p>
        <div v-if="post.is_mine || post.can_delete" class="post-actions">
          <BaseButton v-if="post.is_mine" :to="{ name: boardRoute(board, 'edit'), params: { id: post.id } }">
            수정
          </BaseButton>
          <BaseButton v-if="post.can_delete" variant="danger" @click="removePost">삭제</BaseButton>
        </div>
      </article>

      <!-- 건의사항: 운영자 답변 (없으면 상태 안내) -->
      <section v-if="board === 'SUGGEST'" class="card answer" aria-labelledby="answer-title">
        <h2 id="answer-title" class="card-title">운영자 답변</h2>
        <template v-if="post.answer">
          <p class="content">{{ post.answer }}</p>
          <p class="meta">
            <time :datetime="post.answered_at">{{ formatKstDateTime(post.answered_at) }}</time>
          </p>
        </template>
        <p v-else class="muted">아직 답변이 없습니다. 운영자가 확인하면 처리 상태와 답변을 남깁니다.</p>

        <form v-if="post.can_answer" class="answer-form" @submit.prevent="saveAnswer">
          <label for="answer-status">처리 상태</label>
          <select id="answer-status" v-model="answerForm.status">
            <option v-for="s in STATUSES" :key="s.value" :value="s.value">{{ s.label }}</option>
          </select>
          <label for="answer-text">답변 (비우면 답변을 지웁니다)</label>
          <textarea id="answer-text" v-model="answerForm.answer" rows="4" :maxlength="LIMITS.answer"></textarea>
          <div class="row-end">
            <span class="muted" role="status">{{ answerMessage }}</span>
            <BaseButton type="submit" variant="primary" :loading="answerSaving">상태·답변 저장</BaseButton>
          </div>
        </form>
      </section>

      <section class="card comments" aria-labelledby="comments-title">
        <h2 id="comments-title" class="card-title">댓글 {{ post.comments.length }}</h2>
        <ul v-if="post.comments.length" class="comment-list">
          <li v-for="c in post.comments" :key="c.id">
            <p class="meta">
              <span class="who">{{ c.author }}</span>
              <time :datetime="c.created_at">{{ formatKstDateTime(c.created_at) }}</time>
              <button v-if="c.can_delete" type="button" class="link-button" @click="removeComment(c)">삭제</button>
            </p>
            <p class="content">{{ c.content }}</p>
          </li>
        </ul>

        <form v-if="auth.isLoggedIn" class="comment-form" @submit.prevent="addComment">
          <label for="comment-text" class="sr-only">댓글</label>
          <textarea
            id="comment-text"
            v-model="comment"
            rows="3"
            :maxlength="LIMITS.comment"
            placeholder="댓글을 남겨 보세요"
            :aria-invalid="!!commentError"
          ></textarea>
          <div class="row-end">
            <span v-if="commentError" class="error" role="alert">{{ commentError }}</span>
            <BaseButton type="submit" variant="primary" :loading="commenting">댓글 올리기</BaseButton>
          </div>
        </form>
        <p v-else class="muted">
          <RouterLink :to="{ name: 'login', query: { next: route.fullPath } }">로그인</RouterLink>하면 댓글을 쓸 수
          있습니다.
        </p>
      </section>

      <p v-if="actionError" class="error" role="alert">{{ actionError }}</p>
    </template>
  </section>
</template>

<style scoped>
.back {
  margin-bottom: var(--space-3);
  font-size: var(--font-size-sm);
}
.back a {
  color: var(--color-text-muted);
  text-decoration: none;
}
.card + .card {
  margin-top: var(--space-4);
}
.post-head {
  padding-bottom: var(--space-3);
  margin-bottom: var(--space-4);
  border-bottom: 1px solid var(--color-border);
}
.post-title {
  font-size: var(--font-size-lg);
  color: var(--color-heading);
  overflow-wrap: anywhere;
}
.post-title .badge {
  margin-right: var(--space-1);
  vertical-align: 3px;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
  margin-top: var(--space-1);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
/* 본문은 줄바꿈을 그대로 보인다 (HTML로 해석하지 않는다: Vue가 글자로 넣는다) */
.content {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.7;
}
.post-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
.answer-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--color-border);
}
.answer-form label {
  margin-top: var(--space-2);
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-heading);
}
select,
textarea {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  color: var(--color-text);
  font: inherit;
}
select {
  align-self: flex-start;
  min-height: 40px;
}
textarea {
  width: 100%;
  line-height: 1.6;
  resize: vertical;
}
select:focus,
textarea:focus {
  outline: none;
  border-color: var(--color-heading);
  box-shadow: var(--focus-ring);
}
.row-end {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
.comment-list {
  list-style: none;
  padding: 0;
  margin-bottom: var(--space-4);
}
.comment-list li {
  padding: var(--space-3) 0;
  border-top: 1px solid var(--color-border);
}
.comment-list .meta {
  margin: 0 0 var(--space-1);
}
.who {
  color: var(--color-heading);
  font-weight: 700;
}
.link-button {
  margin-left: auto;
  padding: 0;
  border: 0;
  background: none;
  color: var(--color-text-muted);
  font-size: var(--font-size-sm);
  cursor: pointer;
  text-decoration: underline;
}
</style>

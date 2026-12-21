<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { createPost, fetchPost, updatePost } from '@/api/community'
import BaseButton from '@/components/common/BaseButton.vue'
import BaseInput from '@/components/common/BaseInput.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import { useWritePage } from '@/components/community/useWritePage'
import { BOARDS, LIMITS } from '@/constants/community'
import { boardRoute } from '@/utils/community'

// SCR-022 글 쓰기·수정 (REQ-COM-001, 002). 회원 전용 라우트. id가 있으면 수정.
// 수정은 글쓴이만 된다: 남의 글이면 입력 칸 대신 안내를 보인다(서버도 403으로 막는다).
// 조회·저장과 늦은 응답 처리는 useWritePage에 있다.
const props = defineProps({
  board: { type: String, required: true },
  id: { type: Number, default: null },
})
const info = computed(() => BOARDS[props.board])
const isEdit = computed(() => props.id != null)
const { form, errors, message, loading, saving, blocked, save, cancel } = useWritePage(props, {
  api: { fetchPost, createPost, updatePost },
  router: useRouter(),
})
</script>

<template>
  <section class="community-write">
    <header class="page-head">
      <h1 class="page-title">{{ info.title }} {{ isEdit ? '글 수정' : '글쓰기' }}</h1>
    </header>

    <div class="card">
      <LoadingSpinner v-if="loading" label="글을 불러오는 중…" />
      <div v-else-if="blocked" class="state" role="alert">
        <p class="error">{{ blocked }}</p>
        <BaseButton :to="{ name: boardRoute(board) }">목록으로</BaseButton>
      </div>
      <form v-else class="form" novalidate @submit.prevent="save">
        <p v-if="board === 'SUGGEST' && !isEdit" class="callout">
          어떤 화면에서 무엇이 불편했는지 적어 주시면 더 빨리 확인할 수 있습니다.
        </p>
        <BaseInput
          v-model="form.title"
          label="제목"
          :maxlength="LIMITS.title"
          :error="errors.title?.[0]"
          :hint="`${form.title.length} / ${LIMITS.title}자`"
        />
        <div class="field">
          <label for="post-content">내용</label>
          <textarea
            id="post-content"
            v-model="form.content"
            rows="12"
            :maxlength="LIMITS.content"
            :class="{ invalid: errors.content }"
            :aria-invalid="!!errors.content"
            aria-describedby="post-content-msg"
          ></textarea>
          <p v-if="errors.content" id="post-content-msg" class="msg error">{{ errors.content[0] }}</p>
          <p v-else id="post-content-msg" class="msg">{{ form.content.length }} / {{ LIMITS.content }}자</p>
        </div>
        <p v-if="message" class="error" role="alert">{{ message }}</p>
        <div class="actions">
          <BaseButton @click="cancel">취소</BaseButton>
          <BaseButton type="submit" variant="primary" :loading="saving">{{ isEdit ? '수정' : '올리기' }}</BaseButton>
        </div>
      </form>
    </div>
  </section>
</template>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
label {
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-heading);
}
textarea {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  color: var(--color-text);
  font: inherit;
  line-height: 1.6;
  resize: vertical;
}
textarea:focus {
  outline: none;
  border-color: var(--color-heading);
  box-shadow: var(--focus-ring);
}
textarea.invalid {
  border-color: var(--color-danger);
}
.msg {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.msg.error {
  color: var(--color-danger);
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}
</style>

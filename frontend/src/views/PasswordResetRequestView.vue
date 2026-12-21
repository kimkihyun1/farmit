<script setup>
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import http from '@/api/http'
import BaseButton from '@/components/common/BaseButton.vue'
import BaseInput from '@/components/common/BaseInput.vue'
import { fieldErrors } from '@/api/interceptors'

// 비밀번호 찾기 1단계. 가입한 이메일을 받아 서버가 재설정 링크를 메일로 보낸다 (POST /api/auth/password-reset).
// 가입된 이메일인지는 알려 주지 않는다: 서버가 항상 같은 204로 답한다.
const email = ref('')
const loading = ref(false)
const sent = ref(false)
const errors = ref({})
const formError = ref('')

async function submit() {
  errors.value = {}
  formError.value = ''
  loading.value = true
  try {
    await http.post('/auth/password-reset', { email: email.value })
    sent.value = true
  } catch (e) {
    if (e.apiError?.status === 429) formError.value = '요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.'
    else errors.value = fieldErrors(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <section class="auth-card card">
    <h1 class="page-title">비밀번호 찾기</h1>
    <div v-if="sent" role="status">
      <p>
        입력하신 이메일로 가입된 계정이 있으면 비밀번호 재설정 링크를 보냈습니다. 링크는 30분 동안만 유효합니다.
        메일이 오지 않으면 스팸함을 확인해 주세요.
      </p>
      <RouterLink class="back" :to="{ name: 'login' }">로그인으로 돌아가기</RouterLink>
    </div>
    <form v-else novalidate @submit.prevent="submit">
      <p class="lead">가입할 때 입력한 이메일을 적어 주세요. 비밀번호를 다시 정하는 링크를 보내 드립니다.</p>
      <BaseInput
        v-model.trim="email"
        label="이메일"
        type="email"
        autocomplete="email"
        required
        :error="errors.email?.[0]"
      />
      <p v-if="formError" class="error" role="alert">{{ formError }}</p>
      <BaseButton type="submit" variant="primary" :loading="loading" :disabled="!email">재설정 링크 보내기</BaseButton>
      <p class="links">
        <RouterLink :to="{ name: 'find-username' }">아이디 찾기</RouterLink>
        <RouterLink :to="{ name: 'login' }">로그인</RouterLink>
      </p>
    </form>
  </section>
</template>

<style scoped>
.auth-card {
  max-width: 400px;
  margin: var(--space-6) auto;
}
form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.lead {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.links {
  display: flex;
  justify-content: space-between;
  font-size: var(--font-size-sm);
}
.links a,
.back {
  color: var(--color-primary);
  font-weight: 700;
}
.back {
  display: inline-block;
  margin-top: var(--space-4);
}
</style>

<script setup>
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import http from '@/api/http'
import BaseButton from '@/components/common/BaseButton.vue'
import BaseInput from '@/components/common/BaseInput.vue'
import { fieldErrors } from '@/api/interceptors'
import { useToastStore } from '@/stores/toast'

// 비밀번호 찾기 2단계. 메일 링크(?uid=&token=)로 들어와 새 비밀번호를 정한다 (POST /api/auth/password-reset/confirm).
// 링크가 만료되었거나 이미 썼으면(INVALID_RESET_TOKEN) 다시 요청하도록 안내한다.
const route = useRoute()
const router = useRouter()
const toast = useToastStore()

const uid = computed(() => String(route.query.uid ?? ''))
const token = computed(() => String(route.query.token ?? ''))
const hasLink = computed(() => !!uid.value && !!token.value)

const password = ref('')
const passwordConfirm = ref('')
const loading = ref(false)
const errors = ref({})
const linkInvalid = ref(false)
const formError = ref('')

// 확인 칸은 서버에 보내기 전에도 바로 알려 준다
const confirmError = computed(() => {
  if (errors.value.new_password_confirm) return errors.value.new_password_confirm[0]
  return passwordConfirm.value && password.value !== passwordConfirm.value ? '비밀번호가 일치하지 않습니다.' : ''
})

async function submit() {
  errors.value = {}
  formError.value = ''
  loading.value = true
  try {
    await http.post('/auth/password-reset/confirm', {
      uid: uid.value,
      token: token.value,
      new_password: password.value,
      new_password_confirm: passwordConfirm.value,
    })
    toast.show('비밀번호를 바꿨습니다. 새 비밀번호로 로그인해 주세요.')
    router.replace({ name: 'login' })
  } catch (e) {
    if (e.apiError?.code === 'INVALID_RESET_TOKEN') linkInvalid.value = true
    else if (e.apiError?.status === 429) formError.value = '요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.'
    else errors.value = fieldErrors(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <section class="auth-card card">
    <h1 class="page-title">비밀번호 재설정</h1>
    <div v-if="!hasLink || linkInvalid" role="alert">
      <p class="error">링크가 올바르지 않거나, 만료되었거나, 이미 사용되었습니다.</p>
      <RouterLink class="back" :to="{ name: 'password-reset' }">재설정 링크 다시 받기</RouterLink>
    </div>
    <form v-else novalidate @submit.prevent="submit">
      <BaseInput
        v-model="password"
        label="새 비밀번호"
        type="password"
        autocomplete="new-password"
        required
        hint="8자 이상, 영문과 숫자를 모두 포함"
        :error="errors.new_password?.[0]"
      />
      <BaseInput
        v-model="passwordConfirm"
        label="새 비밀번호 확인"
        type="password"
        autocomplete="new-password"
        required
        :error="confirmError"
      />
      <p v-if="formError" class="error" role="alert">{{ formError }}</p>
      <BaseButton
        type="submit"
        variant="primary"
        :loading="loading"
        :disabled="!password || !passwordConfirm || !!confirmError"
      >
        비밀번호 바꾸기
      </BaseButton>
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
.back {
  display: inline-block;
  margin-top: var(--space-4);
  color: var(--color-primary);
  font-weight: 700;
}
</style>

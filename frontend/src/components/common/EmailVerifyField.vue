<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import http from '@/api/http'
import { fieldErrors } from '@/api/interceptors'
import BaseButton from './BaseButton.vue'
import BaseInput from './BaseInput.vue'

// 이메일 입력 + 인증번호 확인 (가입, 내 정보의 이메일 등록·변경).
// POST /api/auth/email-code 로 6자리 번호를 메일로 받고, POST /api/auth/email-code/verify 로 확인한다.
// 인증을 마치면 서버가 30분 동안 그 이메일을 "인증됨"으로 기억해서, 그 안에 가입(또는 저장)하면 된다.
// trusted: 이미 등록된 내 이메일. 그대로 두면 다시 인증하지 않는다.
const email = defineModel({ type: String, default: '' })
const verified = defineModel('verified', { type: Boolean, default: false })
const props = defineProps({
  trusted: { type: String, default: '' },
  error: { type: String, default: '' }, // 가입·저장 응답의 email 오류 (예: 이미 사용 중, 인증 필요)
  hint: { type: String, default: '' },
})

const COOLDOWN_SECONDS = 60 // 서버도 1분에 한 번만 보낸다

const code = ref('')
const sent = ref(false)
const done = ref(false) // 이 이메일의 인증을 마쳤다
const sending = ref(false)
const verifying = ref(false)
const cooldown = ref(0)
const message = ref('')
const problem = ref('')
let timer = null

const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase()
const isTrusted = computed(() => !!props.trusted && same(email.value, props.trusted))
const ok = computed(() => isTrusted.value || done.value)
const looksLikeEmail = computed(() => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()))

watch(ok, (v) => (verified.value = v), { immediate: true })

// 이메일을 고치면 이전 번호와 인증은 그 이메일의 것이 아니다
watch(email, () => {
  sent.value = false
  done.value = false
  code.value = ''
  message.value = ''
  problem.value = ''
})

function startCooldown(seconds = COOLDOWN_SECONDS) {
  clearInterval(timer)
  cooldown.value = seconds
  timer = setInterval(() => {
    cooldown.value -= 1
    if (cooldown.value <= 0) clearInterval(timer)
  }, 1000)
}
onBeforeUnmount(() => clearInterval(timer))

async function sendCode() {
  sending.value = true
  problem.value = ''
  message.value = ''
  try {
    await http.post('/auth/email-code', { email: email.value.trim() })
    sent.value = true
    code.value = ''
    message.value = '인증번호를 보냈습니다. 5분 안에 입력해 주세요. 메일이 없으면 스팸함을 확인해 주세요.'
    startCooldown()
  } catch (e) {
    const status = e.apiError?.status
    if (e.apiError?.code === 'EMAIL_CODE_COOLDOWN') {
      sent.value = true
      startCooldown(COOLDOWN_SECONDS)
      problem.value = e.apiError.message
    } else if (status === 429) problem.value = e.apiError.message || '요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.'
    else problem.value = fieldErrors(e).email?.[0] ?? ''
  } finally {
    sending.value = false
  }
}

async function verify() {
  verifying.value = true
  problem.value = ''
  message.value = ''
  try {
    await http.post('/auth/email-code/verify', { email: email.value.trim(), code: code.value.trim() })
    done.value = true
    clearInterval(timer)
    cooldown.value = 0
  } catch (e) {
    problem.value = e.apiError?.message || fieldErrors(e).code?.[0] || ''
    if (e.apiError?.code === 'EMAIL_CODE_EXPIRED') sent.value = false // 번호를 다시 받아야 한다
  } finally {
    verifying.value = false
  }
}

const shownError = computed(() => problem.value || props.error)
const shownHint = computed(() => {
  if (ok.value && !isTrusted.value) return '이메일 인증이 끝났습니다.'
  return message.value || props.hint
})
</script>

<template>
  <div class="email-verify">
    <div class="with-button">
      <BaseInput
        v-model.trim="email"
        label="이메일"
        type="email"
        autocomplete="email"
        required
        :hint="shownHint"
        :error="shownError"
        :disabled="verifying"
      />
      <BaseButton v-if="!ok" :loading="sending" :disabled="!looksLikeEmail || cooldown > 0" @click="sendCode">
        {{ sent ? (cooldown > 0 ? `다시 받기 (${cooldown})` : '다시 받기') : '인증번호 받기' }}
      </BaseButton>
    </div>

    <div v-if="sent && !ok" class="with-button code">
      <BaseInput
        v-model.trim="code"
        label="인증번호"
        inputmode="numeric"
        autocomplete="one-time-code"
        maxlength="6"
        placeholder="6자리 숫자"
        @keydown.enter.prevent="code.length === 6 && verify()"
      />
      <BaseButton :loading="verifying" :disabled="code.length !== 6" @click="verify">확인</BaseButton>
    </div>
  </div>
</template>

<style scoped>
.email-verify {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.with-button {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
.with-button > :first-child {
  flex: 1;
}
.with-button > button {
  margin-top: var(--space-5); /* 이름표 높이만큼 내려 입력칸과 줄을 맞춘다 */
  flex-shrink: 0;
}
</style>

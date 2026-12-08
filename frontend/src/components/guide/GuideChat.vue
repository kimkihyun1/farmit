<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import mascotUrl from '@/assets/mascot.svg'
import { GUIDE_GREETING, GUIDE_TOPICS } from '@/constants/guide'
import { useAuthStore } from '@/stores/auth'
import { CHAT_MAX_LENGTH, chatAskRoute } from '@/utils/chat'

// 서비스 안내 챗봇. 화면 오른쪽 아래 떠 있는 버튼을 누르면 작은 채팅 창이 열린다. App.vue에 한 번만 둔다.
// 질문 버튼을 누르면 미리 써 둔 답(constants/guide.js)을 말풍선으로 보여 준다. 서버·LLM을 부르지 않는다.
// 물어보는 입구는 여기 하나다: 회원은 창 아래 입력칸에 쓰면 AI 챗봇 화면(SCR-011)으로 가서 바로 전송된다.
// 비회원에게는 입력칸 대신 가입 안내를 보여 준다.
const HIDDEN_ROUTES = ['chat', 'login', 'signup'] // AI 챗봇 화면과 겹치거나 입력 폼을 가리는 화면

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const question = ref('')
const remaining = computed(() => auth.user?.chat_remaining_today ?? null)

// 질문을 들고 AI 챗봇 화면으로 간다 (실제 전송은 채팅 화면이 한다). 화면이 바뀌면 아래 watch가 창을 닫는다
function askAi() {
  const to = chatAskRoute(question.value)
  if (!to) return
  question.value = ''
  router.push(to)
}
const open = ref(false)
const messages = ref([]) // [{ role: 'user' | 'guide', text, links? }]
const log = ref(null)

const visible = computed(() => !HIDDEN_ROUTES.includes(route.name))
const topics = computed(() => GUIDE_TOPICS.filter((t) => !t.guestOnly || !auth.isLoggedIn))

// 답의 바로가기를 눌러 화면이 바뀌면 창을 닫는다 (작은 화면에서 본문을 가리지 않게)
watch(
  () => route.fullPath,
  () => (open.value = false),
)

async function ask(topic) {
  messages.value.push({ role: 'user', text: topic.question })
  messages.value.push({ role: 'guide', text: topic.answer, links: topic.links })
  await nextTick()
  log.value?.scrollTo({ top: log.value.scrollHeight, behavior: 'smooth' })
}
</script>

<template>
  <div v-if="visible" class="guide" @keydown.esc="open = false">
    <section v-if="open" id="guide-chat" class="window" role="dialog" aria-label="서비스 안내">
      <header>
        <div>
          <h2 class="card-title">팜잇 안내</h2>
          <p class="sub">사용법 안내와 AI에게 묻기</p>
        </div>
        <button type="button" class="close" aria-label="안내 닫기" @click="open = false">✕</button>
      </header>

      <div ref="log" class="log" aria-live="polite">
        <div class="bubble guide-msg">{{ GUIDE_GREETING }}</div>
        <template v-for="(m, i) in messages" :key="i">
          <div v-if="m.role === 'user'" class="bubble user">{{ m.text }}</div>
          <div v-else class="bubble guide-msg">
            <p>{{ m.text }}</p>
            <p v-if="m.links?.length" class="links">
              <RouterLink v-for="l in m.links" :key="l.name" :to="{ name: l.name }">{{ l.label }} →</RouterLink>
            </p>
          </div>
        </template>
      </div>

      <div class="chips">
        <button v-for="t in topics" :key="t.key" type="button" @click="ask(t)">{{ t.question }}</button>
      </div>
      <form v-if="auth.isLoggedIn" class="ask" @submit.prevent="askAi">
        <label for="guide-ask" class="sr-only">AI 챗봇에게 직접 묻기</label>
        <input
          id="guide-ask"
          v-model="question"
          type="text"
          :maxlength="CHAT_MAX_LENGTH"
          placeholder="직접 묻기: 사과 잎에 갈색 반점이 생겼어요"
        />
        <button type="submit" :disabled="!question.trim()">묻기</button>
      </form>
      <p v-if="auth.isLoggedIn && remaining != null" class="sub">오늘 남은 질문 {{ remaining }}회</p>
      <p v-else-if="!auth.isLoggedIn" class="sub">
        직접 묻는 AI 챗봇은 <RouterLink :to="{ name: 'signup' }">가입</RouterLink>하면 쓸 수 있어요.
      </p>
    </section>

    <button
      type="button"
      class="fab"
      :class="{ open }"
      :aria-label="open ? '안내·질문 창 닫기' : '안내·질문 창 열기'"
      :aria-expanded="open"
      aria-controls="guide-chat"
      @click="open = !open"
    >
      <span v-if="open" aria-hidden="true">✕</span>
      <img v-else :src="mascotUrl" alt="" />
      <!-- 마우스를 올리면 버튼 왼쪽에 뜨는 말풍선 (닫혀 있을 때만) -->
      <span v-if="!open" class="tip" aria-hidden="true">안내·질문하기</span>
    </button>
  </div>
</template>

<style scoped>
.guide {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 900; /* 하단 탭 바(20) 위, 토스트(1000) 아래 */
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: var(--space-3);
}
.tip {
  position: absolute;
  /* 버튼의 왼쪽 위 대각선(45도). 뾰족한 오른쪽 아래 모서리가 꼬리 노릇을 하며 버튼을 가리킨다 */
  right: calc(100% - 3px);
  bottom: calc(100% - 3px);
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-lg) var(--radius-lg) var(--radius-sm) var(--radius-lg);
  background: var(--color-primary);
  color: var(--color-on-primary);
  font-size: var(--font-size-sm);
  font-weight: 700;
  white-space: nowrap;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
  /* 버튼 쪽 모서리에서 살짝 커지며 나타난다 */
  transform-origin: bottom right;
  transform: scale(0.85);
  opacity: 0;
  pointer-events: none;
  transition:
    opacity 0.15s,
    transform 0.15s;
}
/* 마우스가 있는 기기에서만 (터치 화면에서는 눌렀을 때 남아 보이지 않게) */
@media (hover: hover) {
  .fab:hover .tip,
  .fab:focus-visible .tip {
    opacity: 1;
    transform: scale(1);
  }
}
.fab {
  position: relative;
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border: 1px solid var(--color-border-hover);
  border-radius: 50%;
  background: var(--color-background-soft);
  color: var(--color-on-primary);
  font-size: var(--font-size-lg);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
  cursor: pointer;
}
.fab img {
  height: 40px;
  margin-top: -4px; /* 새싹만큼 위로 올려 얼굴이 원 가운데에 오게 */
}
.fab:hover {
  background: var(--color-background-mute);
}
/* 열려 있을 때는 닫기(✕) 버튼: 강조색 바탕 */
.fab.open {
  border-color: transparent;
  background: var(--color-primary);
}
.fab.open:hover {
  background: var(--color-primary-hover);
}
.fab:focus-visible,
.close:focus-visible,
.chips button:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.window {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  width: 340px;
  max-width: calc(100vw - 32px);
  max-height: min(560px, calc(100vh - 120px));
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-background);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.12);
}
header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--color-border);
}
.sub {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.close {
  padding: 2px var(--space-2);
  border: 0;
  border-radius: var(--radius);
  background: none;
  color: var(--color-text-muted);
  cursor: pointer;
}
.log {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-height: 120px;
  overflow-y: auto;
}
.bubble {
  max-width: 90%;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-lg);
  font-size: var(--font-size-sm);
  line-height: 1.6;
}
.bubble.user {
  align-self: flex-end;
  background: var(--color-primary);
  color: var(--color-on-primary);
}
.bubble.guide-msg {
  align-self: flex-start;
  background: var(--color-background-soft);
}
.links {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  margin-top: var(--space-1);
}
.links a {
  color: var(--color-primary);
  font-size: var(--font-size-sm);
  font-weight: 700;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.chips button {
  padding: var(--space-1) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius-pill);
  background: var(--color-background);
  font-size: var(--font-size-sm);
  cursor: pointer;
}
.chips button:hover {
  background: var(--color-background-mute);
}
/* 직접 묻기: 입력칸 + 버튼 한 줄 */
.ask {
  display: flex;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--color-border);
}
.ask input {
  flex: 1;
  min-width: 0;
  min-height: 40px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
}
.ask input:focus {
  outline: none;
  border-color: var(--color-heading);
  box-shadow: var(--focus-ring);
}
.ask button {
  flex: none;
  padding: 0 var(--space-4);
  border: 0;
  border-radius: var(--radius);
  background: var(--color-primary);
  color: var(--color-on-primary);
  font-size: var(--font-size-sm);
  font-weight: 700;
  cursor: pointer;
}
.ask button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.sub a {
  color: var(--color-primary);
}
/* 모바일에서는 하단 탭 바(60px) 위로 올린다 */
@media (max-width: 767px) {
  .guide {
    right: 16px;
    bottom: calc(76px + env(safe-area-inset-bottom));
  }
  .window {
    max-height: calc(100vh - 180px);
  }
}
</style>

<script setup>
import { ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { isPage } from '@/constants/navigation'
import { useAlertStore } from '@/stores/alerts'
import { useAuthStore } from '@/stores/auth'
import ThemeToggle from './ThemeToggle.vue'
import { useNav } from './useNav'
import mascotUrl from '@/assets/mascot.svg'

// PC(768px 이상) 왼쪽 옆 메뉴 (docs/screens.md 1절). 모든 화면을 묶음별로 펼쳐 보여 준다 → 하위 탭이 필요 없다.
// 모바일에서는 숨기고 위쪽 막대(AppHeader) + 하단 탭 바(AppTabBar) + 묶음 안 탭(SectionTabs)을 쓴다.
// 읽지 않은 알림 수를 불러오는 일은 AppHeader가 한다 (PC에서도 숨겨진 채로 살아 있다).
const auth = useAuthStore()
const alertStore = useAlertStore()
const route = useRoute()
const router = useRouter()
const { sections } = useNav()

// 접기·펴기: 접으면 버튼만 남은 좁은 띠가 된다. 새로 고쳐도 유지되게 브라우저에 저장한다.
const COLLAPSED_KEY = 'farmit.sidebarCollapsed'
const collapsed = ref(localStorage.getItem(COLLAPSED_KEY) === '1')
function toggle() {
  collapsed.value = !collapsed.value
  localStorage.setItem(COLLAPSED_KEY, collapsed.value ? '1' : '0')
}

async function logout() {
  await auth.logout()
  router.push({ name: 'login' })
}
</script>

<template>
  <aside class="sidebar" :class="{ collapsed }">
    <div class="top">
      <RouterLink v-if="!collapsed" :to="{ name: 'dashboard' }" class="logo">
        <img :src="mascotUrl" alt="" class="logo-mark" />
        팜잇
      </RouterLink>
      <button
        type="button"
        class="toggle"
        :aria-expanded="!collapsed"
        :aria-label="collapsed ? '메뉴 펴기' : '메뉴 접기'"
        :title="collapsed ? '메뉴 펴기' : '메뉴 접기'"
        @click="toggle"
      >
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
          <rect x="3.5" y="4.5" width="17" height="15" rx="2.5" />
          <path d="M9.5 4.5v15" />
        </svg>
      </button>
    </div>

    <nav v-if="!collapsed" class="menu" aria-label="주 메뉴">
      <section v-for="s in sections" :key="s.key" class="group">
        <h2 class="group-title">{{ s.label }}</h2>
        <RouterLink
          v-for="p in s.pages"
          :key="p.name"
          :to="{ name: p.name }"
          class="link"
          :class="{ active: isPage(p, route.name) }"
          :aria-current="isPage(p, route.name) ? 'page' : undefined"
        >
          {{ p.label }}
          <span v-if="p.name === 'alerts' && alertStore.unreadCount" class="count">
            {{ alertStore.unreadCount }}<span class="sr-only">개 안 읽음</span>
          </span>
        </RouterLink>
      </section>
    </nav>

    <div v-if="!collapsed" class="foot">
      <template v-if="auth.isLoggedIn">
        <RouterLink v-if="auth.user.is_staff" :to="{ name: 'ops' }" class="link" :class="{ active: ['ops', 'ops-members'].includes(route.name) }">운영 현황</RouterLink>
        <RouterLink :to="{ name: 'mypage' }" class="link" :class="{ active: route.name === 'mypage' }">내 정보</RouterLink>
        <button type="button" class="link" @click="logout">로그아웃</button>
      </template>
      <template v-else>
        <RouterLink :to="{ name: 'login' }" class="link" :class="{ active: route.name === 'login' }">로그인</RouterLink>
        <RouterLink :to="{ name: 'signup' }" class="link" :class="{ active: route.name === 'signup' }">회원가입</RouterLink>
      </template>
      <ThemeToggle class="theme" />
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  display: none;
}
@media (min-width: 768px) {
  .sidebar {
    position: sticky;
    top: 0;
    flex: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    width: 216px;
    height: 100vh;
    padding: var(--space-4) var(--space-3);
    overflow-y: auto;
    border-right: 1px solid var(--color-border);
    background: var(--color-background);
  }
  .sidebar.collapsed {
    width: 56px;
    padding-inline: var(--space-2);
  }
}
.top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.collapsed .top {
  justify-content: center;
}
.toggle {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: var(--radius);
  background: none;
  color: var(--color-text-muted);
  cursor: pointer;
}
.toggle:hover {
  background: var(--color-background-soft);
  color: var(--color-heading);
}
.toggle:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.logo {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-2);
  font-size: var(--font-size-lg);
  font-weight: 700;
  color: var(--color-heading);
  text-decoration: none;
}
.logo-mark {
  height: 32px;
}
.menu {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}
.group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.group-title {
  padding: 0 var(--space-2) var(--space-1);
  font-size: var(--font-size-xs);
  font-weight: 500;
  color: var(--color-text-muted);
}
.link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius);
  background: none;
  color: var(--color-text);
  font-size: var(--font-size-sm);
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}
.link:hover {
  background: var(--color-background-soft);
}
.link:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
/* 지금 있는 화면: 회색 면 + 굵은 글자 (강조색은 쓰지 않는다) */
.link.active {
  background: var(--color-background-mute);
  color: var(--color-heading);
  font-weight: 700;
}
.count {
  min-width: 20px;
  padding: 0 var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--color-danger);
  color: var(--color-on-danger);
  font-size: var(--font-size-xs);
  font-weight: 500;
  line-height: 20px;
  text-align: center;
}
.foot {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border);
}
.theme {
  margin: var(--space-2) var(--space-2) 0;
  align-self: flex-start;
}
</style>

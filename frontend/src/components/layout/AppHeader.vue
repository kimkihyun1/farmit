<script setup>
import { computed, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { useAlertStore } from '@/stores/alerts'
import { useAuthStore } from '@/stores/auth'
import { useCurrentItemStore } from '@/stores/currentItem'
import ThemeToggle from './ThemeToggle.vue'
import mascotUrl from '@/assets/mascot.svg'

// 모바일(768px 미만) 위쪽 막대 (docs/screens.md 1절): 로고 · 다크 모드 · 검색 · 알림 · 내 정보.
// PC에서는 화면에 보이지 않고 옆 메뉴(AppSidebar)가 대신한다. 그래도 항상 붙어 있으므로
// 로그인 상태에 따라 읽지 않은 알림 수를 불러오는 일은 여기서 한다.
const auth = useAuthStore()

// 읽지 않은 알림 수 (stores/alerts). 로그인하면 불러오고, 로그아웃하면 지운다. null·0이면 숫자를 숨긴다.
// 상세 화면에서 읽음 처리하면 스토어가 줄여서 여기도 바로 바뀐다.
// 로그아웃하면 '지금 보는 품목'도 지워 다음 사용자에게 이어지지 않게 한다.
const alertStore = useAlertStore()
const currentItem = useCurrentItemStore()
const unreadCount = computed(() => alertStore.unreadCount)
watch(
  () => auth.isLoggedIn,
  (loggedIn) => {
    if (loggedIn) return alertStore.refreshUnread()
    alertStore.reset()
    currentItem.reset()
  },
  { immediate: true },
)
</script>

<template>
  <header class="app-header">
    <div class="bar">
      <RouterLink :to="{ name: 'dashboard' }" class="logo">
        <img :src="mascotUrl" alt="" class="logo-mark" />
        팜잇
      </RouterLink>

      <div class="utils">
        <ThemeToggle />
        <RouterLink :to="{ name: 'search' }" class="icon-link" aria-label="검색">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="M20 20l-4-4" />
          </svg>
        </RouterLink>
        <RouterLink v-if="auth.isLoggedIn" :to="{ name: 'alerts' }" class="icon-link" aria-label="알림">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z" />
            <path d="M10 20a2 2 0 0 0 4 0" />
          </svg>
          <span v-if="unreadCount" class="count-badge">{{ unreadCount }}</span>
        </RouterLink>
        <RouterLink v-if="auth.isLoggedIn" :to="{ name: 'mypage' }" class="icon-link" aria-label="내 정보">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="8" r="4" />
            <path d="M4 21a8 8 0 0 1 16 0" />
          </svg>
        </RouterLink>
        <RouterLink v-if="!auth.isLoggedIn" :to="{ name: 'login' }" class="text-link login">로그인</RouterLink>
      </div>
    </div>
  </header>
</template>

<style scoped>
.app-header {
  display: none;
  position: sticky;
  top: 0;
  z-index: 20;
  border-bottom: 1px solid var(--color-border);
  background: var(--color-background);
}
.bar {
  padding: 0 var(--space-4);
  min-height: 52px;
  display: flex;
  align-items: center;
  gap: var(--space-4);
}
.logo {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-weight: 800;
  font-size: var(--font-size-lg);
  color: var(--color-heading);
  text-decoration: none;
}
.logo-mark {
  height: 34px;
}
.utils {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 2px;
}
.icon-link {
  position: relative;
  display: flex;
  padding: var(--space-2);
  border-radius: var(--radius);
  color: var(--color-text);
}
.icon-link:hover {
  background: var(--color-background-mute);
}
.icon-link.router-link-exact-active {
  color: var(--color-primary);
}
.text-link {
  margin-left: var(--space-1);
  padding: var(--space-1) var(--space-3);
  border: 0;
  border-radius: var(--radius);
  background: none;
  color: var(--color-text-muted);
  font: inherit;
  font-size: var(--font-size-sm);
  text-decoration: none;
  cursor: pointer;
}
.text-link:hover {
  background: var(--color-background-mute);
  color: var(--color-heading);
}
.login {
  color: var(--color-heading);
  font-weight: 700;
}
svg {
  width: 22px;
  height: 22px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
/* 읽지 않은 알림 수. 전역 .badge(라벨)와 겹치지 않게 count-badge라 부른다 */
.count-badge {
  position: absolute;
  top: 2px;
  left: 20px;
  min-width: 18px;
  padding: 0 var(--space-1);
  border-radius: var(--radius-pill);
  background: var(--color-danger);
  color: var(--color-on-danger);
  font-size: var(--font-size-xs); /* 배지 안 숫자라 변수보다 작게 */
  line-height: 18px;
  text-align: center;
}

/* 모바일에서만 보인다. 메뉴는 하단 탭 바, 로그아웃은 내 정보 화면에 있다 */
@media (max-width: 767px) {
  .app-header {
    display: block;
  }
}
</style>

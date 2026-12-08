<script setup>
import { RouterView } from 'vue-router'
import AppHeader from './components/layout/AppHeader.vue'
import AppFooter from './components/layout/AppFooter.vue'
import AppSidebar from './components/layout/AppSidebar.vue'
import AppTabBar from './components/layout/AppTabBar.vue'
import SectionTabs from './components/layout/SectionTabs.vue'
import ToastList from './components/ToastList.vue'
import GuideChat from './components/guide/GuideChat.vue'
</script>

<template>
  <!-- PC: 왼쪽 옆 메뉴 + 본문. 모바일: 위쪽 막대 + 본문 + 하단 탭 바 (docs/screens.md 1절) -->
  <div class="shell">
    <AppSidebar />
    <div class="column">
      <AppHeader />
      <main class="app-main">
        <SectionTabs />
        <RouterView />
      </main>
      <AppFooter />
    </div>
  </div>
  <AppTabBar />
  <GuideChat />
  <ToastList />
</template>

<style scoped>
.shell {
  flex: 1;
  display: flex;
}
.column {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.app-main {
  flex: 1;
  width: 100%;
  max-width: 1120px;
  margin: 0 auto;
  padding: var(--space-5) var(--space-5);
}
@media (max-width: 767px) {
  .app-main {
    padding: var(--space-4);
  }
}
</style>

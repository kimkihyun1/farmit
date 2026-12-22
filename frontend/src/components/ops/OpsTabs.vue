<script setup>
import { RouterLink, useRoute } from 'vue-router'

// 관리자 화면 사이를 옮기는 탭 (docs/screens.md 3절). PC·모바일 모두 보인다.
const TABS = [
  { name: 'ops', label: '운영 현황' },
  { name: 'ops-members', label: '회원 관리' },
]
const route = useRoute()
</script>

<template>
  <nav class="ops-tabs" aria-label="관리자 메뉴">
    <RouterLink
      v-for="t in TABS"
      :key="t.name"
      :to="{ name: t.name }"
      class="tab"
      :class="{ active: route.name === t.name }"
      :aria-current="route.name === t.name ? 'page' : undefined"
    >
      {{ t.label }}
    </RouterLink>
  </nav>
</template>

<style scoped>
/* SectionTabs와 같은 선 탭 */
.ops-tabs {
  display: flex;
  gap: var(--space-5);
  margin-bottom: var(--space-2);
  box-shadow: inset 0 -1px 0 var(--color-border);
}
.tab {
  padding: var(--space-2) 0;
  border-bottom: 2px solid transparent;
  color: var(--color-text-muted);
  font-weight: 700;
  text-decoration: none;
}
.tab:hover {
  color: var(--color-heading);
}
.tab.active {
  border-bottom-color: var(--color-heading);
  color: var(--color-heading);
}
</style>

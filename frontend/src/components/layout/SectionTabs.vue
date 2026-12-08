<script setup>
import { RouterLink, useRoute } from 'vue-router'
import { useNav } from './useNav'

// 메뉴 안의 하위 탭 (docs/screens.md 1절). 예: 시세 = 가격 통계 · 날씨·사건 뒤 가격.
// 보이는 화면이 2개 이상인 메뉴에서만 본문 위에 보인다. 품목은 stores/currentItem이 이어 주므로 주소에 싣지 않는다.
const route = useRoute()
const { current } = useNav()
</script>

<template>
  <nav v-if="current && current.pages.length > 1" class="section-tabs" :aria-label="`${current.label} 메뉴`">
    <RouterLink
      v-for="p in current.pages"
      :key="p.name"
      :to="{ name: p.name }"
      class="tab"
      :class="{ active: route.name === p.name }"
      :aria-current="route.name === p.name ? 'page' : undefined"
    >
      {{ p.label }}
    </RouterLink>
  </nav>
</template>

<style scoped>
/* 선 탭 (SEED Tabs): 아래 가는 선 위에, 지금 화면만 짙은 글자 + 2px 선 */
.section-tabs {
  display: flex;
  gap: var(--space-5);
  margin-bottom: var(--space-5);
  overflow-x: auto;
  box-shadow: inset 0 -1px 0 var(--color-border); /* 테두리 대신 안쪽 선: 탭의 2px 선이 그 위에 겹친다 */
}
.tab {
  flex: none;
  padding: var(--space-2) 0;
  border-bottom: 2px solid transparent;
  color: var(--color-text-muted);
  font-weight: 700;
  text-decoration: none;
  white-space: nowrap;
}
.tab:hover {
  color: var(--color-heading);
}
.tab.active {
  border-bottom-color: var(--color-heading);
  color: var(--color-heading);
}
</style>

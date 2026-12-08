<script setup>
import { useThemeStore } from '@/stores/theme'

// 라이트·다크 모드 스위치 (헤더 오른쪽). 켜짐 = 다크. 고른 값은 stores/theme이 기억한다.
// 스위치 앞에 지금 모드 이름(Light / Dark)을 적는다. 글자를 눌러도 바뀐다.
const theme = useThemeStore()
</script>

<template>
  <button
    type="button"
    class="theme-toggle"
    role="switch"
    :aria-checked="theme.mode === 'dark'"
    aria-label="다크 모드"
    :title="theme.mode === 'dark' ? '라이트 모드로 바꾸기' : '다크 모드로 바꾸기'"
    @click="theme.toggle"
  >
    <span class="label" aria-hidden="true">{{ theme.mode === 'dark' ? 'Dark' : 'Light' }}</span>
    <span class="track" aria-hidden="true"><span class="knob"></span></span>
  </button>
</template>

<style scoped>
.theme-toggle {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--space-1);
  margin-right: var(--space-1);
  padding: var(--space-1);
  border: 0;
  border-radius: var(--radius-pill);
  background: none;
  cursor: pointer;
}
.theme-toggle:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.label {
  min-width: 34px; /* Light·Dark 폭 차이로 옆 아이콘이 밀리지 않게 */
  text-align: right;
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-text);
}
.track {
  width: 44px;
  height: 24px;
  padding: 2px;
  border: 2px solid var(--color-text);
  border-radius: var(--radius-pill);
}
.knob {
  display: block;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--color-text);
  transition: transform 0.15s;
}
.theme-toggle[aria-checked='true'] .knob {
  transform: translateX(20px);
}
</style>

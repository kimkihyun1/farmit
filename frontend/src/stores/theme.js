import { defineStore } from 'pinia'
import { ref } from 'vue'

// 화면 모드(라이트·다크). <html data-theme="light|dark"> 값으로 base.css의 색 변수를 바꾼다.
// 처음에는 운영체제 설정을 따르고, 헤더 스위치로 한 번 고르면 그 값을 이 브라우저(localStorage)에 기억한다.
// 첫 화면이 번쩍이지 않게 index.html의 짧은 스크립트가 같은 규칙으로 먼저 적용한다 (키 이름을 바꾸면 거기도 고친다).
const THEME_KEY = 'farmit:theme'

function savedMode() {
  try {
    const v = globalThis.localStorage?.getItem(THEME_KEY)
    return v === 'light' || v === 'dark' ? v : null
  } catch {
    return null // 저장소를 못 쓰는 환경(사생활 보호 모드 등)에서는 운영체제 설정만 따른다
  }
}

export const useThemeStore = defineStore('theme', () => {
  const systemDark = globalThis.matchMedia?.('(prefers-color-scheme: dark)')
  const mode = ref(savedMode() ?? (systemDark?.matches ? 'dark' : 'light'))

  function apply(next) {
    mode.value = next
    document.documentElement.dataset.theme = next
  }
  apply(mode.value)

  // 직접 고른 적이 없으면 운영체제 설정이 바뀔 때 따라간다
  systemDark?.addEventListener('change', (e) => {
    if (!savedMode()) apply(e.matches ? 'dark' : 'light')
  })

  function toggle() {
    apply(mode.value === 'dark' ? 'light' : 'dark')
    try {
      globalThis.localStorage?.setItem(THEME_KEY, mode.value)
    } catch {
      // 저장하지 못해도 이번 방문 동안은 고른 모드로 보인다
    }
  }

  return { mode, toggle }
})

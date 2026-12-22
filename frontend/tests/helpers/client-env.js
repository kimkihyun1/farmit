// vitest 환경 (vite.config.js의 test.environment): 화면 파일(.vue)을 브라우저용으로 변환한다 (기본 node 환경은 서버 렌더링용으로 바꿔 이벤트가 없다).
// 실제 브라우저는 아니다. DOM은 helpers/render.js의 작은 흉내로 대신한다.
export default {
  name: 'client-env',
  viteEnvironment: 'client',
  setup: () => ({ teardown() {} }),
}

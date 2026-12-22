import http from '@/api/http'

// 네이버 지도 JavaScript API v3 불러오기. 지도를 쓰는 화면에서만 부르고 한 번 받은 스크립트는 다시 쓴다.
// Client ID는 서버 설정(.env NAVER_MAP_CLIENT_ID)에서 받는다 (docs/api.md 2.3 GET /api/map-config).
const SCRIPT_URL = 'https://oapi.map.naver.com/openapi/v3/maps.js'
const TIMEOUT_MS = 15000 // 설정 조회와 스크립트 준비를 각각 이 시간까지만 기다린다

let loading = null
let sdkReady = false // 준비 콜백이 한 번이라도 왔는지 (시간 초과 뒤에 늦게 온 것도)
let attempts = 0
let authError = null
const authFailureHandlers = new Set()

/** 인증 실패를 받을 함수를 등록한다. 돌려받은 함수를 부르면 해제된다 (화면을 떠날 때 부른다). */
export function onNaverAuthFailure(handler) {
  authFailureHandlers.add(handler)
  return () => authFailureHandlers.delete(handler)
}

function loadScript(clientId) {
  return new Promise((resolve, reject) => {
    // 시도마다 콜백 이름을 다르게 해서, 시간이 초과된 앞 시도의 늦은 콜백이 새 시도를 끝내지 못하게 한다
    const readyName = `__farmitNaverMapReady${++attempts}`
    const script = document.createElement('script')
    const fail = (message) => {
      clearTimeout(timer)
      script.remove()
      reject(new Error(message))
    }
    const timer = setTimeout(() => fail('네이버 지도 준비가 시간 안에 끝나지 않았습니다.'), TIMEOUT_MS)
    // 시간 초과 때는 콜백을 남겨 둔다. 늦게라도 오면 스스로 지우고, 다음에 스크립트를 또 받지 않게 한다
    window[readyName] = () => {
      delete window[readyName]
      clearTimeout(timer)
      sdkReady = true
      resolve()
    }
    script.src = `${SCRIPT_URL}?ncpKeyId=${encodeURIComponent(clientId)}&callback=${readyName}`
    script.async = true
    script.onerror = () => {
      delete window[readyName]
      fail('네이버 지도 스크립트를 받지 못했습니다.')
    }
    document.head.append(script)
  })
}

async function load() {
  if (!sdkReady) {
    const res = await http.get('/map-config', { timeout: TIMEOUT_MS })
    // 설정을 기다리는 사이에, 시간이 초과된 앞 시도의 준비·인증 실패가 늦게 올 수 있다. 그러면 스크립트를 또 받지 않는다
    if (authError) throw authError
    if (sdkReady) return window.naver.maps
    const clientId = res.data.data.naver_map_client_id
    if (!clientId) throw new Error('NAVER_MAP_CLIENT_ID가 설정되지 않았습니다.')
    // 인증 실패는 스크립트를 받은 뒤에 따로 알려 준다 (Client ID가 틀렸거나 콘솔에 등록하지 않은 주소).
    // 늦게 올 수 있어 계속 남겨 둔다. 화면 함수는 authFailureHandlers에만 있으므로 떠난 화면을 붙잡지 않는다
    window.navermap_authFailure = () => {
      authError = new Error('네이버 지도 인증 실패. 콘솔의 Client ID와 웹 서비스 URL을 확인하세요.')
      for (const handler of [...authFailureHandlers]) handler(authError)
    }
    await loadScript(clientId)
  }
  return window.naver.maps
}

/** naver.maps를 돌려준다. 못 받으면 reject하고 다음에 부를 때 다시 시도한다 (인증 실패는 새로고침 전까지 다시 시도하지 않는다). */
export async function loadNaverMaps() {
  if (authError) throw authError
  loading ??= load().catch((e) => {
    loading = null
    throw e
  })
  return loading
}

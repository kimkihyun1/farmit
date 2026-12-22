import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick } from 'vue'

// 네이버 지도 스크립트 로딩·정리. 실제 네이버 서버와 Client ID는 쓰지 않는다 (document·window를 흉내 낸다)
vi.mock('@/api/http', () => ({ default: { get: vi.fn() } }))

const { createApp } = createRenderer({
  createComment: () => ({}), createText: () => ({}), createElement: () => ({}), insert() {}, remove() {},
  setText() {}, setElementText() {}, patchProp() {}, parentNode: () => null, nextSibling: () => null,
})

let scripts // 문서에 붙인 script 요소들
let win
let http
let naverMap
const readyKeys = () => Object.keys(win).filter((k) => k.startsWith('__farmit'))
const ready = (i) => win[new URL(scripts[i].src).searchParams.get('callback')]()
const settle = () => vi.advanceTimersByTimeAsync(0)
const TIMEOUT = 15000

beforeEach(async () => {
  vi.useFakeTimers()
  scripts = []
  win = { naver: { maps: { Map: vi.fn() } } }
  vi.stubGlobal('window', win)
  vi.stubGlobal('document', {
    createElement: () => ({ remove: vi.fn() }),
    head: { append: (s) => scripts.push(s) },
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })
  vi.spyOn(console, 'warn').mockImplementation(() => {})
  vi.resetModules() // 모듈에 남는 로딩 상태를 테스트마다 새로
  http = (await import('@/api/http')).default
  http.get.mockReset().mockResolvedValue({ data: { data: { naver_map_client_id: 'test-id' } } })
  naverMap = await import('@/utils/naverMap')
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('스크립트 로딩', () => {
  it('한 번 받으면 다시 쓰고, 준비 콜백과 타이머를 정리한다', async () => {
    const both = Promise.all([naverMap.loadNaverMaps(), naverMap.loadNaverMaps()])
    await settle()
    ready(0)
    expect(await both).toEqual([win.naver.maps, win.naver.maps])
    await naverMap.loadNaverMaps()
    expect(scripts).toHaveLength(1)
    expect(readyKeys()).toEqual([])
    expect(vi.getTimerCount()).toBe(0)
  })

  it('네트워크 오류면 실패하고 다음에 다시 받는다', async () => {
    const first = expect(naverMap.loadNaverMaps()).rejects.toThrow('받지 못했습니다')
    await settle()
    scripts[0].onerror()
    await first
    expect(readyKeys()).toEqual([])
    expect(vi.getTimerCount()).toBe(0)
    const second = naverMap.loadNaverMaps()
    await settle()
    ready(1)
    expect(await second).toBe(win.naver.maps)
  })

  it('준비 콜백이 오지 않으면 시간 초과로 끝나고, 앞 시도의 늦은 콜백이 새 시도를 끝내지 않는다', async () => {
    const first = expect(naverMap.loadNaverMaps()).rejects.toThrow('시간 안에')
    await vi.advanceTimersByTimeAsync(TIMEOUT)
    await first
    let done = false
    const second = naverMap.loadNaverMaps().then(() => (done = true))
    await settle()
    ready(0)
    await settle()
    expect(done).toBe(false)
    ready(1)
    await second
    expect(done).toBe(true)
    expect(readyKeys()).toEqual([])
  })

  it('시간 초과 뒤에 늦게라도 준비되면 다음에는 스크립트를 또 받지 않는다', async () => {
    const first = expect(naverMap.loadNaverMaps()).rejects.toThrow()
    await vi.advanceTimersByTimeAsync(TIMEOUT)
    await first
    ready(0)
    expect(await naverMap.loadNaverMaps()).toBe(win.naver.maps)
    expect(scripts).toHaveLength(1)
  })

  // 첫 시도가 시간 초과된 뒤, 두 번째 시도가 설정 응답을 기다리는 상태를 만든다
  async function retryWaitingForConfig() {
    const first = expect(naverMap.loadNaverMaps()).rejects.toThrow('시간 안에')
    await vi.advanceTimersByTimeAsync(TIMEOUT)
    await first
    let answer
    http.get.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    const second = naverMap.loadNaverMaps()
    second.catch(() => {})
    await settle()
    return { second, answerConfig: () => answer({ data: { data: { naver_map_client_id: 'test-id' } } }) }
  }

  it('다시 시도하며 설정을 기다리는 사이 앞 시도가 준비되면 그 SDK를 쓰고 스크립트를 또 받지 않는다', async () => {
    const { second, answerConfig } = await retryWaitingForConfig()
    ready(0)
    answerConfig()
    expect(await second).toBe(win.naver.maps)
    expect(scripts).toHaveLength(1)
  })

  it('다시 시도하며 설정을 기다리는 사이 인증에 실패하면 스크립트를 또 받지 않고 실패로 끝낸다', async () => {
    const { second, answerConfig } = await retryWaitingForConfig()
    win.navermap_authFailure()
    answerConfig()
    await expect(second).rejects.toThrow('인증 실패')
    await expect(naverMap.loadNaverMaps()).rejects.toThrow('인증 실패')
    expect(scripts).toHaveLength(1)
  })
})

describe('지도 화면 (MarketMap)', () => {
  async function open() {
    const MarketMap = (await import('@/components/home/MarketMap.vue')).default
    let map
    const app = createApp({ render: () => h({ ...MarketMap, render: () => null }, { points: [], ref: (m) => (map = m ?? map) }) })
    app.mount({})
    await settle()
    return { app, state: map.$.setupState }
  }

  it('준비 콜백이 오지 않으면 안내로 바뀐다', async () => {
    const { app, state } = await open()
    expect(state.failed).toBe(false)
    await vi.advanceTimersByTimeAsync(TIMEOUT)
    expect(state.failed).toBe(true)
    app.unmount()
  })

  it('불러오는 중에 화면을 떠나면 지도를 만들지 않는다', async () => {
    const { app } = await open()
    app.unmount()
    ready(0)
    await settle()
    expect(win.naver.maps.Map).not.toHaveBeenCalled()
  })

  it('늦은 인증 실패는 지금 열린 화면에만 알리고, 떠난 화면에는 알리지 않는다', async () => {
    const old = await open()
    const current = await open() // 새 화면이 먼저 뜨고 앞 화면이 나중에 정리되는 순서
    old.app.unmount()
    win.navermap_authFailure()
    await nextTick()
    expect(old.state.failed).toBe(false)
    expect(current.state.failed).toBe(true)
    current.app.unmount()
    // 인증 실패는 다시 받아도 같으므로 다음 화면은 바로 안내한다
    const again = await open()
    expect(again.state.failed).toBe(true)
    expect(scripts).toHaveLength(1)
    again.app.unmount()
  })
})

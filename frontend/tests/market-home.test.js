import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import http from '@/api/http'
import { loadNaverMaps } from '@/utils/naverMap'
import DashboardView from '@/views/DashboardView.vue'
import { fire, mount } from './helpers/render'

// 홈(SCR-003) 도매시장 가격 지도를 실제 템플릿으로 그려 사용자가 누르는 대로 확인한다.
// API 응답과 네이버 지도만 가짜다 (실제 서버·Client ID를 쓰지 않는다).
vi.mock('@/api/http', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
vi.mock('@/utils/naverMap', () => ({ loadNaverMaps: vi.fn(), onNaverAuthFailure: () => () => {} }))
// 품목 선택 상자는 화면 배치를 재서 열리므로 품목 버튼으로 대신한다
vi.mock('@/components/common/ItemSelect.vue', async () => {
  const { h } = await import('vue')
  const setup = (p, { emit }) => () => p.items.map((it) => h('button', { onClick: () => emit('update:modelValue', it.item_id) }, it.name))
  return { default: { props: ['modelValue', 'items'], emits: ['update:modelValue'], setup } }
})
// 지도와 무관한 입력 폼은 그리지 않는다
vi.mock('@/components/recommend/SellNowTrial.vue', () => ({ default: { render: () => null } }))

const fail = (code) => Object.assign(new Error(code), { apiError: { code, message: `${code} 안내` } })
const MARKETS = [
  { market_id: 'a', name: '가락', sido: '서울특별시', is_reference: true, lat: 37.5, lng: 127.1 },
  { market_id: 'b', name: '강릉', sido: '강원도', is_reference: false, lat: 37.7, lng: 128.9 },
  { market_id: 'zero', name: '좌표없음', sido: '경기도', is_reference: false, lat: 0, lng: 0 },
]
const LATEST = '2026-12-21'
const priceRows = (p) => MARKETS.map((m) => ({ market_id: m.market_id, market_name: m.name, avg_price: p, volume_kg: 10, status: 'closed' }))

let api // 주소 → 응답을 만드는 함수. 던지면 실패
let calls
let markers // 지도에 올라가 있는 마커
let app
let root

function fakeMaps() {
  markers = new Set()
  class Marker {
    constructor(o) {
      this.title = o.title
      markers.add(this)
    }
    setMap() {
      markers.delete(this)
    }
  }
  class Map {
    getSize = () => ({ width: 400, height: 400 })
    getCenter = () => ({ lat: 36, lng: 128 })
    getProjection = () => ({ fromCoordToOffset: (c) => ({ x: c.lng * 50, y: -c.lat * 50 }) })
    fitBounds() {}
    setSize() {}
    setCenter() {}
    setOptions() {}
    destroy() {}
  }
  const Empty = class { extend() {} }
  return {
    Map, Marker, LatLngBounds: Empty, Size: Empty, Point: Empty,
    LatLng: class { constructor(lat, lng) { Object.assign(this, { lat, lng }) } },
    Event: { addListener() {} }, Position: {}, ZoomControlStyle: {},
  }
}

const settle = () => vi.advanceTimersByTimeAsync(1).then(() => nextTick())
const byTag = (tag, text) => root.all((n) => n.tag === tag && n.textContent.includes(text))[0]
const dateInput = () => root.all((n) => n.tag === 'input' && n.props.type === 'date')[0]
const notice = () => root.all((n) => n.props.class === 'notice')[0]?.textContent ?? ''
const list = () => root.all((n) => n.props.class === 'list-name').map((n) => n.textContent)
const picked = () => root.all((n) => String(n.props.class).startsWith('picked'))[0]?.textContent ?? ''
const countOf = (url) => calls.filter((c) => c.url === url).length
const settledDates = () => calls.filter((c) => c.url === '/prices/compare').map((c) => c.params.date)
async function click(tag, text) {
  fire(byTag(tag, text), 'click')
  await settle()
}
async function typeDate(value) {
  dateInput().value = value
  fire(dateInput(), 'change')
  await settle()
  fire(dateInput(), 'blur')
  await settle()
}

async function openHome() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['prices', 'farming', 'signup', 'login', 'landing', 'cases', 'alerts', 'recommend'].map((name) => ({ path: `/${name}`, name, component: {} })),
  })
  ;({ app, root } = mount(DashboardView, {}, (a) => {
    a.use(createPinia())
    a.use(router)
    a.config.warnHandler = () => {} // 지도와 무관한 링크 이름까지 다 등록하지 않는다
  }))
  await settle()
  await settle()
}

beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-22T03:00:00Z') })
  vi.stubGlobal('document', {
    addEventListener() {}, removeEventListener() {},
    createElement: () => ({ append() {} }),
  })
  vi.stubGlobal('ResizeObserver', class {
    constructor(fn) { this.fn = fn }
    observe() { this.fn([{ contentRect: { width: 400, height: 400 } }]) }
    disconnect() {}
  })
  loadNaverMaps.mockReset().mockResolvedValue(fakeMaps())
  calls = []
  api = {
    '/items': () => ({ data: [{ item_id: 1, name: '사과', is_forecast: true }, { item_id: 2, name: '배' }] }),
    '/markets': () => ({ data: MARKETS }),
    '/prices/realtime': () => ({ data: priceRows(3000), meta: {} }),
    '/prices/compare': ({ date }) => ({ data: priceRows(date ? 1000 : 2000), meta: { date: date ?? LATEST } }),
    '/prices/daily': () => ({ data: [] }),
  }
  http.get.mockReset().mockImplementation(async (url, { params = {} } = {}) => {
    calls.push({ url, params })
    if (!api[url]) throw fail('NOT_FOUND')
    return { data: await api[url](params) }
  })
})
afterEach(() => {
  app?.unmount()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('정산 날짜 입력', () => {
  it('날짜를 입력하고 칸을 떠나면 그 날짜가 남고, 요청은 한 번만 간다', async () => {
    await openHome()
    await click('button', '날짜별 정산가')
    expect(dateInput().value).toBe(LATEST)
    await typeDate('2026-12-01')
    expect(dateInput().value).toBe('2026-12-01')
    expect(settledDates()).toEqual([undefined, '2026-12-01'])
    expect(picked()).toContain('2026-12-01 확정 평균가')
  })

  it('미래·너무 이른 날짜·지운 값은 요청하지 않고, 칸을 떠나면 보던 날짜로 돌아온다', async () => {
    await openHome()
    await click('button', '날짜별 정산가')
    for (const bad of ['2027-01-01', '0002-12-01', '']) {
      await typeDate(bad)
      expect(dateInput().value).toBe(LATEST)
    }
    expect(settledDates()).toEqual([undefined])
  })

  it('"최근 정산가 보기"는 전에 고른 날짜를 버리고, 탭만 바꾸면 고른 날짜를 이어 본다', async () => {
    api['/prices/realtime'] = () => { throw fail('DATA_NOT_READY') }
    await openHome()
    await click('button', '날짜별 정산가')
    await typeDate('2026-12-01')
    await click('button', '실시간 경매가')
    await click('button', '날짜별 정산가')
    expect(dateInput().value).toBe('2026-12-01')
    await click('button', '실시간 경매가')
    calls.length = 0
    await click('button', '최근 정산가 보기')
    expect(settledDates()).toEqual([undefined])
    expect(dateInput().value).toBe(LATEST)
    expect(picked()).toContain(`${LATEST} 확정 평균가`)
  })
})

describe('지도 안내', () => {
  it('불러오는 중 · 수집 전 · 조회 실패를 지도 위에 띄우고, 가격을 받으면 사라진다', async () => {
    let answer
    api['/prices/realtime'] = () => new Promise((resolve, reject) => (answer = { resolve, reject }))
    await openHome()
    expect(notice()).toContain('가격을 불러오는 중')
    answer.reject(fail('DATA_NOT_READY'))
    await settle()
    expect(notice()).toContain('아직 수집되지')
    await click('button', '새로고침')
    answer.reject(fail('INTERNAL_ERROR'))
    await settle()
    expect(notice()).toContain('가격을 불러오지 못했습니다')
    await click('button', '다시 시도')
    answer.resolve({ data: priceRows(3000), meta: {} })
    await settle()
    expect(notice()).toBe('')
  })

  it('시장 목록을 못 받으면 위치 실패를 알리고 가격 목록은 유지하며, 다시 불러오면 마커가 나온다', async () => {
    api['/markets'] = () => { throw fail('INTERNAL_ERROR') }
    await openHome()
    expect(notice()).toContain('시장 위치를 불러오지 못했습니다')
    expect(list()).toHaveLength(3)
    expect(markers.size).toBe(0)
    api['/markets'] = () => ({ data: MARKETS })
    await click('button', '시장 위치 다시 불러오기')
    expect(notice()).toBe('')
    expect([...markers].map((m) => m.title.split(' ')[0]).sort()).toEqual(['가락', '강릉']) // 좌표 0은 빠진다
    expect(countOf('/prices/realtime')).toBe(1) // 가격은 다시 부르지 않는다
    expect(countOf('/prices/daily')).toBe(1) // 빠졌던 브리핑 시세도 채운다
  })

  it('주간 가격만 실패하면 지도는 그대로이고, 품목을 바꿔도 시장 목록을 다시 부르지 않는다', async () => {
    api['/prices/daily'] = () => { throw fail('INTERNAL_ERROR') }
    await openHome()
    expect(notice()).toBe('')
    expect(markers.size).toBe(2)
    await click('button', '배')
    expect(calls.filter((c) => c.url === '/prices/realtime').map((c) => c.params.item_id)).toEqual([1, 2])
    expect(countOf('/markets')).toBe(1)
  })
})

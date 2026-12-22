import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, reactive } from 'vue'
import { createPinia } from 'pinia'
import { fetchRealtimePrices, fetchSettledPrices } from '@/api/prices'
import MarketPricePanel from '@/components/home/MarketPricePanel.vue'

// 홈 도매시장 가격(SCR-003)의 요청 순서·상태 전환. 브라우저 없이 화면 로직만 돌린다 (그리기는 비워 둔다)
vi.mock('@/api/http', () => ({ default: { get: vi.fn() } }))
vi.mock('@/api/prices', () => ({ fetchRealtimePrices: vi.fn(), fetchSettledPrices: vi.fn() }))

const { createApp } = createRenderer({
  createComment: () => ({}), createText: () => ({}), createElement: () => ({}), insert() {}, remove() {},
  setText() {}, setElementText() {}, patchProp() {}, parentNode: () => null, nextSibling: () => null,
})

const MARKETS = [
  { market_id: 'a', name: '가', sido: '서울특별시', lat: 37.5, lng: 127 },
  { market_id: 'zero', name: '좌표없음', sido: '서울특별시', lat: 0, lng: 0 },
]
const row = (price, market_id = 'a') => ({ market_id, market_name: market_id, avg_price: price, volume_kg: 100 })
const answer = (price, date) => ({ data: [row(price)], meta: { date } })
const notReady = () => Object.assign(new Error(), { apiError: { code: 'DATA_NOT_READY', message: '오늘 수집 전입니다.' } })
const serverError = () => Object.assign(new Error(), { apiError: { code: 'INTERNAL_ERROR', message: '' } })

// 응답 시점을 테스트가 정하는 요청들. calls[i].resolve(응답) / reject(오류)
function manual(mock) {
  const calls = []
  mock.mockImplementation((...args) => new Promise((resolve, reject) => calls.push({ args, resolve, reject })))
  return calls
}
const flush = async () => {
  for (let i = 0; i < 5; i++) await nextTick()
}

let app
let props
let realtime
let settled
let onVisible
function open() {
  props = reactive({ item: { item_id: 1, name: '사과' }, markets: MARKETS })
  const Panel = { ...MarketPricePanel, render: () => null }
  let panel
  app = createApp({ render: () => h(Panel, { ...props, ref: (p) => (panel = p ?? panel) }) })
  app.use(createPinia())
  app.mount({})
  return panel.$.setupState
}
const price = (s) => s.points.map((p) => p.price)

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-22T03:00:00Z') })
  vi.stubGlobal('document', {
    addEventListener: (_, fn) => (onVisible = fn),
    removeEventListener: (_, fn) => onVisible === fn && (onVisible = null),
  })
  realtime = manual(fetchRealtimePrices)
  settled = manual(fetchSettledPrices)
})
afterEach(() => {
  app?.unmount()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function openSettled() {
  const state = open()
  state.tab = 'settled'
  await flush()
  settled[0].resolve(answer(2100, '2026-12-21'))
  await flush()
  expect(price(state)).toEqual([2100])
  return state
}

describe('늦은 응답과 앞 가격', () => {
  it('날짜를 바꾸면 새 응답이 오기 전까지 앞 날짜 가격을 지도·상세·목록 어디에도 보이지 않는다', async () => {
    const state = await openSettled()
    state.moveDate(-1)
    await flush()
    expect(state.shownDate).toBe('2026-12-20')
    expect(price(state)).toEqual([null])
    expect(state.selected).toBeNull()
    expect(state.traded).toEqual([])
    expect(state.mapNotice).toContain('불러오는 중')
    settled[1].resolve(answer(2000, '2026-12-20'))
    await flush()
    expect(price(state)).toEqual([2000])
  })

  it('날짜를 빠르게 여러 번 바꾸면 마지막 날짜의 결과만 쓰고, 바꿀 때마다 한 번만 요청한다', async () => {
    const state = await openSettled()
    state.moveDate(-1)
    await flush()
    state.moveDate(-1)
    await flush()
    expect(settled.map((c) => c.args[1])).toEqual(['', '2026-12-20', '2026-12-19'])
    settled[2].resolve(answer(1900, '2026-12-19'))
    settled[1].resolve(answer(2000, '2026-12-20'))
    await flush()
    expect(price(state)).toEqual([1900])
  })

  it('품목 A → B로 바꾼 뒤 B → A 순서로 응답해도 B 가격을 유지한다', async () => {
    const state = open()
    await flush()
    props.item = { item_id: 2, name: '배' }
    await flush()
    expect(realtime.map((c) => c.args[0])).toEqual([1, 2])
    realtime[1].resolve(answer(222))
    await flush()
    realtime[0].resolve(answer(111))
    await flush()
    expect(price(state)).toEqual([222])
  })

  it('실시간 → 정산으로 바꾼 뒤 늦게 온 실시간 응답은 버린다', async () => {
    const state = await openSettled()
    realtime[0].resolve(answer(999))
    await flush()
    expect(price(state)).toEqual([2100])
    expect(state.meta.date).toBe('2026-12-21')
  })

  it('앞 요청의 늦은 실패가 최신 성공 화면을 덮어쓰지 않는다', async () => {
    const state = await openSettled()
    realtime[0].reject(serverError())
    await flush()
    expect(price(state)).toEqual([2100])
    expect([state.failed, state.notReady, state.loading, state.mapNotice]).toEqual([false, '', false, ''])
  })
})

describe('가격을 모르는 상태와 거래 없음', () => {
  it('불러오는 중 · 503 수집 전 · 500 오류는 지도 안내가 서로 다르다', async () => {
    const state = open()
    await flush()
    expect(state.mapNotice).toContain('불러오는 중')
    realtime[0].reject(notReady())
    await flush()
    expect(state.mapNotice).toContain('아직 수집되지')
    expect(state.failed).toBe(false)
    state.load()
    realtime[1].reject(serverError())
    await flush()
    expect(state.mapNotice).toContain('불러오지 못했습니다')
    expect(state.notReady).toBe('')
  })

  it('휴장일은 조회 성공이라 안내 없이 거래 없음으로 보인다', async () => {
    const state = open()
    state.tab = 'settled'
    await flush()
    settled[0].resolve({ data: [row(null)], meta: { date: '2026-12-20' } })
    await flush()
    expect(state.mapNotice).toBe('')
    expect(price(state)).toEqual([null])
    expect(state.traded).toEqual([])
  })

  it('좌표가 0인 시장은 지도에서만 빠지고 목록에는 남는다', async () => {
    const state = open()
    await flush()
    realtime[0].resolve({ data: [row(100), row(300, 'zero')], meta: {} })
    await flush()
    expect(state.points.map((p) => p.market_id)).toEqual(['a'])
    expect(state.traded.map((r) => r.market_id)).toEqual(['zero', 'a'])
  })
})

describe('정산 날짜 범위', () => {
  it('미래와 2000-01-01 이전은 요청하지 않는다 (직접 입력·하루 전·하루 뒤)', async () => {
    const state = await openSettled()
    for (const bad of ['2026-12-22', '1999-12-31', '0002-12-20', '']) state.setDate(bad)
    state.moveDate(1)
    await flush()
    expect(settled).toHaveLength(1)
    state.setDate('2000-01-01')
    await flush()
    state.moveDate(-1)
    await flush()
    expect(settled.map((c) => c.args[1])).toEqual(['', '2000-01-01'])
  })

  it('한국 시간 자정이 지나 화면에 돌아오면 새 날짜를 고를 수 있고, 화면을 떠나면 이벤트를 해제한다', async () => {
    const state = await openSettled()
    vi.setSystemTime(new Date('2026-12-22T14:59:00Z')) // 한국 23:59
    onVisible()
    expect(state.maxDate).toBe('2026-12-21')
    vi.setSystemTime(new Date('2026-12-22T15:01:00Z')) // 한국 00:01
    onVisible()
    expect(state.maxDate).toBe('2026-12-22')
    state.setDate('2026-12-22')
    await flush()
    expect(settled.at(-1).args[1]).toBe('2026-12-22')
    app.unmount()
    app = null
    expect(onVisible).toBeNull()
  })
})

import { describe, expect, it } from 'vitest'
import { buildMarketPoints, placeLabels } from '@/utils/marketMap'

const SIZE = { width: 70, height: 36 }

describe('지도에 찍을 시장', () => {
  const markets = [
    { market_id: 'a', name: '가', lat: 37.5, lng: 127 },
    { market_id: 'b', name: '나', lat: 36.3, lng: 127.4 },
    { market_id: 'c', name: '다', lat: null, lng: null },
  ]

  it('가격 행을 시장 좌표에 붙이고, 행이 없으면 거래 없는 점, 좌표가 없으면 뺀다', () => {
    const points = buildMarketPoints(markets, [{ market_id: 'a', avg_price: 1444, volume_kg: 7460 }])
    expect(points).toEqual([
      { market_id: 'a', name: '가', lat: 37.5, lng: 127, price: 1444, volume: 7460 },
      { market_id: 'b', name: '나', lat: 36.3, lng: 127.4, price: null, volume: 0 },
    ])
  })

  it('좌표가 0(미입력)이거나 숫자가 아니면 뺀다 (하나만 0이어도)', () => {
    const at = (market_id, lat, lng) => ({ market_id, name: market_id, lat, lng })
    const list = [at('ok', 36.3, 127.4), at('zero', 0, 0), at('lat0', 0, 127), at('lng0', 37, 0), at('nan', NaN, 127), at('none')]
    expect(buildMarketPoints(list, []).map((p) => p.market_id)).toEqual(['ok'])
  })

  it('가격을 아직 못 받아도 시장 점은 나온다', () => {
    expect(buildMarketPoints(markets, []).map((p) => p.price)).toEqual([null, null])
    expect(buildMarketPoints(undefined, undefined)).toEqual([])
  })
})

describe('가격표 자리', () => {
  it('떨어져 있으면 모두 점 위에 단다', () => {
    expect(placeLabels([{ id: 'a', x: 100, y: 100 }, { id: 'b', x: 300, y: 300 }], SIZE)).toEqual({ a: 'top', b: 'top' })
  })

  it('위가 막히면 옆으로 옮긴다', () => {
    // b의 위쪽 자리는 a의 점을 가리므로 오른쪽으로
    expect(placeLabels([{ id: 'a', x: 100, y: 100 }, { id: 'b', x: 100, y: 125 }], SIZE)).toEqual({ a: 'top', b: 'right' })
  })

  it('몰려 있으면 앞선 시장부터 달고 자리가 없는 시장은 점으로 남긴다', () => {
    const crowd = Array.from({ length: 12 }, (_, i) => ({ id: `m${i}`, x: 100 + (i % 4) * 12, y: 100 + Math.floor(i / 4) * 12 }))
    const sides = placeLabels(crowd, SIZE)
    expect(Object.keys(sides).length).toBeLessThan(12)
  })

  it('지도 가장자리에서 잘리는 자리는 피한다', () => {
    const bounds = { width: 300, height: 300 }
    expect(placeLabels([{ id: 'a', x: 10, y: 150 }], SIZE, { bounds })).toEqual({ a: 'right' })
    expect(placeLabels([{ id: 'a', x: 150, y: 10 }], SIZE, { bounds, forcedId: 'a' })).toEqual({ a: 'bottom' })
    expect(placeLabels([{ id: 'a', x: -200, y: 150 }], SIZE, { bounds })).toEqual({}) // 화면 밖 시장
  })

  it('고른 시장은 자리가 없어도 반드시 단다', () => {
    const crowd = Array.from({ length: 25 }, (_, i) => ({ id: `m${i}`, x: 100 + (i % 5) * 12, y: 100 + Math.floor(i / 5) * 12 }))
    expect(placeLabels(crowd, SIZE)).not.toHaveProperty('m12')
    expect(placeLabels(crowd, SIZE, { forcedId: 'm12' })).toHaveProperty('m12')
  })
})

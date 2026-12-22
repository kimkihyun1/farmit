// 홈 도매시장 지도(SCR-003)에서 쓰는 순수 함수. 화면 컴포넌트와 떼어 테스트한다 (tests/market-map.test.js).

// 0은 좌표 미입력이다 (backend/prices/routes.py has_coords와 같은 기준)
const hasCoord = (v) => Number.isFinite(v) && v !== 0

/**
 * 시장 목록(좌표)과 가격 행을 합쳐 지도에 찍을 점으로 만든다. 좌표가 없는 시장(비었거나 0)은 뺀다.
 * rows는 당일 경매가(/prices/realtime)와 정산가(/prices/compare) 어느 쪽이든 된다. 행이 없거나 가격이 없으면 거래 없는 점(price null).
 */
export function buildMarketPoints(markets, rows) {
  const byId = new Map((rows ?? []).map((r) => [r.market_id, r]))
  return (markets ?? [])
    .filter((m) => hasCoord(m.lat) && hasCoord(m.lng))
    .map((m) => ({
      market_id: m.market_id,
      name: m.name,
      lat: m.lat,
      lng: m.lng,
      price: byId.get(m.market_id)?.avg_price ?? null,
      volume: byId.get(m.market_id)?.volume_kg ?? 0,
    }))
}

// 가격표를 점의 어느 쪽에 둘지. 앞에서부터 겹치지 않는 자리를 고른다
const SIDES = ['top', 'right', 'left', 'bottom']
const GAP = 8 // 점 중심과 가격표 사이(px)
const DOT = 5 // 다른 시장의 점을 가리지 않게 비워 둘 반지름(px)

function labelBox(p, side, { width, height }) {
  if (side === 'right') return { x: p.x + GAP, y: p.y - height / 2, w: width, h: height }
  if (side === 'left') return { x: p.x - GAP - width, y: p.y - height / 2, w: width, h: height }
  const y = side === 'top' ? p.y - GAP - height : p.y + GAP
  return { x: p.x - width / 2, y, w: width, h: height }
}

const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

/**
 * 가격표끼리, 또 다른 시장의 점과 겹치지 않게 자리를 정한다. 수도권처럼 시장이 몰린 곳은 앞선 것만 가격표를 달고
 * 나머지는 점으로 남는다 (지도를 확대하면 자리가 생겨 나타난다).
 * points: [{ id, x, y }] 지도 왼쪽 위에서 잰 화면 좌표(px), 먼저 보여 줄 순서대로. size: 가격표 크기.
 * bounds: 지도 크기({ width, height }). 주면 가장자리에서 잘리는 자리는 쓰지 않는다.
 * forcedId는 자리가 없어도(다른 표를 덮어도) 반드시 단다 (고른 시장).
 * 반환: { [id]: 'top' | 'right' | 'left' | 'bottom' } 가격표를 다는 시장만
 */
export function placeLabels(points, size, { bounds = null, forcedId = null } = {}) {
  const dots = points.map((p) => ({ id: p.id, x: p.x - DOT, y: p.y - DOT, w: DOT * 2, h: DOT * 2 }))
  const ordered = [...points.filter((p) => p.id === forcedId), ...points.filter((p) => p.id !== forcedId)]
  const boxes = []
  const sides = {}
  for (const p of ordered) {
    const inside = (side) => {
      const box = labelBox(p, side, size)
      return !bounds || (box.x >= 0 && box.y >= 0 && box.x + box.w <= bounds.width && box.y + box.h <= bounds.height)
    }
    const free = (side) => {
      const box = labelBox(p, side, size)
      return inside(side) && !boxes.some((b) => overlaps(b, box)) && !dots.some((d) => d.id !== p.id && overlaps(d, box))
    }
    const side = SIDES.find(free) ?? (p.id === forcedId ? (SIDES.find(inside) ?? 'top') : null)
    if (!side) continue
    sides[p.id] = side
    boxes.push(labelBox(p, side, size))
  }
  return sides
}

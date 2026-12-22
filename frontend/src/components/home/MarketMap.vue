<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { formatWon } from '@/utils/dashboard'
import { placeLabels } from '@/utils/marketMap'
import { loadNaverMaps, onNaverAuthFailure } from '@/utils/naverMap'

// 도매시장 위치에 가격표를 다는 네이버 지도 (SCR-003). 데이터는 부모(MarketPricePanel)가 주고 여기서는 그리기만 한다.
// 지도를 못 띄우면(Client ID 없음·인증 실패·네트워크) 안내만 보여 준다. 가격은 옆 목록에서 그대로 볼 수 있다.
const props = defineProps({
  // [{ market_id, name, lat, lng, price, trend }] 먼저 보여 줄 순서대로. trend: 'up' | 'down' | '' (가격 글자색)
  points: { type: Array, required: true },
  selectedId: { type: String, default: null },
  // 가격이나 시장 위치를 아직 모를 때의 안내 (불러오는 중·수집 전·조회 실패). 있으면 시장을 "거래 없음"으로 표시하지 않는다.
  // 기본 슬롯은 안내 아래에 놓을 버튼
  notice: { type: String, default: '' },
})
const emit = defineEmits(['select'])

const LABEL = { width: 72, height: 38 } // 아래 .mk-label 크기와 같게
const MARGIN = 32 // 전국 보기에서 가장자리 시장과 지도 끝 사이(px)
// 지도 중심이 이 범위 밖(다른 나라)으로 나가지 않게
const KOREA = { south: 33, west: 124.5, north: 38.7, east: 131 }

const box = ref(null)
const el = ref(null)
const failed = ref(false)
let maps = null // naver.maps
let map = null
let markers = []
let observer = null
let offAuthFailure = null
let disposed = false // 지도를 불러오는 사이에 화면을 떠났는지
let fitted = false // 시장이 다 보이게 처음 한 번 맞췄는지
let touched = false // 사용자가 지도를 만졌으면 크기가 바뀌어도 위치를 되돌리지 않는다

const latLng = (p) => new maps.LatLng(p.lat, p.lng)

function fit() {
  if (!map || !props.points.length) return
  const bounds = new maps.LatLngBounds()
  for (const p of props.points) bounds.extend(latLng(p))
  map.fitBounds(bounds, { top: MARGIN, right: MARGIN, bottom: MARGIN, left: MARGIN })
  fitted = true
  touched = false
}

// 지도 왼쪽 위에서 잰 화면 좌표(px). 지도 중심과의 차이로 구한다
function screenPoints(points) {
  const projection = map.getProjection()
  const center = projection.fromCoordToOffset(map.getCenter())
  const { width, height } = map.getSize()
  return points.map((p) => {
    const at = projection.fromCoordToOffset(latLng(p))
    return { id: p.market_id, x: at.x - center.x + width / 2, y: at.y - center.y + height / 2 }
  })
}

// 시장 이름은 DB 값이라 HTML 문자열로 만들지 않고 textContent로 넣는다
function markerElement(p, side) {
  const selected = p.market_id === props.selectedId
  const root = document.createElement('div')
  root.className = ['mk', p.price == null ? (props.notice ? 'unknown' : 'none') : '', selected ? 'selected' : ''].filter(Boolean).join(' ')
  const dot = document.createElement('span')
  dot.className = 'mk-dot'
  root.append(dot)
  if (side) {
    const label = document.createElement('span')
    label.className = `mk-label ${side}`
    const name = document.createElement('span')
    name.className = 'mk-name'
    name.textContent = p.name
    const price = document.createElement('strong')
    price.className = p.trend ?? ''
    price.textContent = p.price == null ? '거래 없음' : formatWon(p.price)
    label.append(name, price)
    root.append(label)
  }
  return root
}

function draw() {
  if (!map || !fitted) return
  for (const m of markers) m.setMap(null)
  // 거래가 없는 시장은 점만 찍는다. 다만 고른 시장이면 "거래 없음" 표를 단다 (가격을 모를 때는 달지 않는다)
  const labeled = props.points.filter((p) => p.price != null || (!props.notice && p.market_id === props.selectedId))
  const { width, height } = map.getSize()
  const sides = placeLabels(screenPoints(labeled), LABEL, { bounds: { width, height }, forcedId: props.selectedId })
  markers = props.points.map((p) => {
    const zIndex = p.market_id === props.selectedId ? 200 : p.price == null ? 1 : 100
    const marker = new maps.Marker({
      map,
      position: latLng(p),
      icon: { content: markerElement(p, sides[p.market_id]), anchor: new maps.Point(0, 0) },
      title: p.price != null ? `${p.name} ${formatWon(p.price)}/kg` : props.notice ? p.name : `${p.name} 거래 없음`,
      zIndex,
    })
    maps.Event.addListener(marker, 'click', () => emit('select', p.market_id))
    maps.Event.addListener(marker, 'mouseover', () => marker.setZIndex(300)) // 겹친 가격표도 가리키면 위로
    maps.Event.addListener(marker, 'mouseout', () => marker.setZIndex(zIndex))
    return marker
  })
}

// 페이지를 내리다 지도에 걸리지 않게: 지도를 한 번 누른 뒤에만 휠 확대(PC)와 한 손가락 이동(휴대폰)을 켠다
const isTouch = globalThis.matchMedia?.('(pointer: coarse)').matches ?? false
const setActive = (on) => map?.setOptions({ scrollWheel: on, draggable: on || !isTouch })
const leaveMap = (e) => {
  if (!el.value?.contains(e.target)) setActive(false)
}

function showFailure(e) {
  if (disposed || failed.value) return
  console.warn('네이버 지도를 띄우지 못했습니다:', e?.message ?? e)
  failed.value = true
  closeMap()
}

function closeMap() {
  const old = map
  map = null // 먼저 비워서 뒤따라오는 idle·watch가 닫힌 지도를 건드리지 않게
  markers = []
  observer?.disconnect()
  try {
    old?.destroy()
  } catch {
    // 인증에 실패하면 네이버 스크립트가 내부 객체를 먼저 비워 destroy가 오류를 낸다. 화면에서는 이미 뺐다
  }
}

onMounted(async () => {
  document.addEventListener('pointerdown', leaveMap)
  offAuthFailure = onNaverAuthFailure(showFailure)
  try {
    maps = await loadNaverMaps()
    if (disposed || failed.value) return
    map = new maps.Map(el.value, {
      center: new maps.LatLng(36.4, 127.9),
      zoom: 7,
      minZoom: 6,
      maxZoom: 15,
      maxBounds: new maps.LatLngBounds(
        new maps.LatLng(KOREA.south, KOREA.west),
        new maps.LatLng(KOREA.north, KOREA.east),
      ),
      zoomControl: true,
      zoomControlOptions: { position: maps.Position.TOP_LEFT, style: maps.ZoomControlStyle.SMALL },
      // 로고를 기본 자리(오른쪽 아래)에 두면 휴대폰에서 떠 있는 질문 버튼(GuideChat)에 가려진다
      logoControlOptions: { position: maps.Position.BOTTOM_LEFT },
      scaleControl: false,
      scrollWheel: false,
      draggable: !isTouch,
    })
  } catch (e) {
    showFailure(e)
    return
  }
  maps.Event.addListener(map, 'click', () => setActive(true))
  maps.Event.addListener(map, 'idle', draw) // 움직이거나 확대하면 가격표 자리를 다시 잡는다
  // 처음 관찰을 시작할 때도 한 번 불려서 첫 화면을 맞춘다
  observer = new ResizeObserver(([entry]) => {
    const { width, height } = entry.contentRect
    if (!map || !width || !height) return
    map.setSize(new maps.Size(width, height))
    if (!touched) fit()
    draw()
  })
  observer.observe(box.value)
})

onBeforeUnmount(() => {
  disposed = true
  document.removeEventListener('pointerdown', leaveMap)
  offAuthFailure?.()
  closeMap()
})

watch(
  () => [props.points, props.selectedId, props.notice],
  () => {
    if (!fitted) fit()
    draw()
  },
)

// 옆 목록에서 고른 시장이 화면 밖이면 가운데로 옮긴다
watch(
  () => props.selectedId,
  (id) => {
    const p = props.points.find((x) => x.market_id === id)
    if (!p || !map || !fitted) return
    const [{ x, y }] = screenPoints([p])
    const { width, height } = map.getSize()
    if (x < 16 || y < 16 || x > width - 16 || y > height - 16) map.setCenter(latLng(p))
  },
)

defineExpose({ reset: () => { fit(); draw() } })
</script>

<template>
  <div ref="box" class="map-box">
    <p v-if="failed" class="fallback">지도를 불러오지 못했습니다. 시장별 가격은 목록에서 볼 수 있습니다.</p>
    <div
      v-else
      ref="el"
      class="map"
      role="group"
      aria-label="도매시장 가격 지도. 같은 내용을 시장 목록에서도 고를 수 있습니다."
      @pointerdown.capture="touched = true"
      @wheel.capture.passive="touched = true"
      @mouseleave="isTouch || setActive(false)"
    ></div>
    <div v-if="notice && !failed" class="notice">
      <p>{{ notice }}</p>
      <slot />
    </div>
  </div>
</template>

<style scoped>
/* isolation: 지도 안쪽 z-index가 머리말·품목 선택 목록 위로 올라오지 않게 가둔다 */
.map-box {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  min-height: 0;
  border-radius: var(--radius);
  background: var(--color-background-mute);
}
.map {
  width: 100%;
  height: 100%;
}
.fallback {
  display: grid;
  place-items: center;
  height: 100%;
  padding: var(--space-5);
  color: var(--color-text-muted);
  text-align: center;
}
.notice {
  position: absolute;
  top: 50%;
  left: 50%;
  z-index: 1;
  width: max-content;
  max-width: calc(100% - 2 * var(--space-4));
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  color: var(--color-heading);
  text-align: center;
  transform: translate(-50%, -50%);
  pointer-events: none; /* 안내 아래의 시장도 누를 수 있게 */
}
.notice :slotted(*) {
  margin-top: var(--space-2);
  pointer-events: auto;
}
.map :deep(.mk) {
  position: absolute;
}
/* 점은 작아도 누르는 자리는 24px */
.map :deep(.mk-dot) {
  position: absolute;
  top: -12px;
  left: -12px;
  width: 24px;
  height: 24px;
}
.map :deep(.mk-dot)::after {
  content: '';
  position: absolute;
  inset: 7px;
  border: 2px solid var(--color-background);
  border-radius: 50%;
  background: var(--color-primary);
}
.map :deep(.mk.none .mk-dot)::after {
  inset: 8px;
  background: var(--color-text-muted);
}
.map :deep(.mk.unknown .mk-dot)::after {
  border-color: var(--color-text-muted);
  background: var(--color-background);
}
.map :deep(.mk-label) {
  position: absolute;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  width: 72px;
  height: 38px;
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  color: var(--color-heading);
  font-size: 13px;
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.map :deep(.mk-name) {
  font-size: 11px;
  color: var(--color-text-muted);
}
.map :deep(.mk-label strong) {
  font-weight: 700;
}
.map :deep(.mk-label .up) {
  color: var(--color-up);
}
.map :deep(.mk-label .down) {
  color: var(--color-down);
}
/* 자리: utils/marketMap.js placeLabels의 GAP 8px과 같게 */
.map :deep(.mk-label.top) {
  bottom: 8px;
  left: -36px;
}
.map :deep(.mk-label.bottom) {
  top: 8px;
  left: -36px;
}
.map :deep(.mk-label.right) {
  top: -19px;
  left: 8px;
}
.map :deep(.mk-label.left) {
  top: -19px;
  right: 8px;
}
.map :deep(.mk.selected .mk-label),
.map :deep(.mk:hover .mk-label) {
  border-color: var(--color-heading);
}
.map :deep(.mk.selected .mk-label) {
  box-shadow: 0 0 0 1px var(--color-heading);
}
</style>

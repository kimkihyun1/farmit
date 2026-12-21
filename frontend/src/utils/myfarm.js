// 내 농사 화면(SCR-019)의 문구 계산. 화면과 따로 두어 테스트한다.

// 현재 단계 선택지 (docs/api.md 2.11 stage). 회원이 직접 고른다
export const STAGES = [
  { value: 'PREPARE', label: '준비 중', description: '아직 심지 않았어요' },
  { value: 'GROWING', label: '재배 중', description: '지금 키우고 있어요' },
  { value: 'SELLING', label: '판매 중', description: '수확했거나 저장해 두고 팔 것이 있어요' },
]

/**
 * 시작까지 남은 칸 수(slots_ahead, 1칸 = 상·중·하순 하나 = 약 10일) → "약 10일 뒤" · "약 2개월 뒤".
 * 한 달(3칸) 미만은 일, 그 뒤는 개월로 반올림한다.
 */
export function aheadText(slots) {
  if (slots < 3) return `약 ${slots * 10}일 뒤`
  return `약 ${Math.round(slots / 3)}개월 뒤`
}

/** 서버로 보낼 본문. 빈 예상 수확량은 null(모름)로 보낸다. 수정할 때는 품목을 보내지 않는다 */
export function farmBody(form, isEdit) {
  const volume = form.expected_volume_kg === '' || form.expected_volume_kg == null ? null : form.expected_volume_kg
  const body = { stage: form.stage, expected_volume_kg: volume }
  return isEdit ? body : { ...body, item_id: form.item_id }
}

/** 판매 추천 바로가기를 보여 줄지: 가격 예측 품목이고 판매 중일 때 */
export function canRecommend(farm) {
  return !!farm && farm.is_forecast && farm.stage === 'SELLING'
}

/** 오늘 할 일 진행 문구: "3개 중 1개 끝냄". 건너뛰거나 내일로 미룬 일은 세지 않는다. 셀 일이 없으면 빈 글자 */
export function todoProgress(todos) {
  const active = todos.filter((t) => !SET_ASIDE.includes(t.state))
  if (!active.length) return ''
  const done = active.filter((t) => t.done).length
  return done === active.length ? `${active.length}개 모두 끝냄` : `${active.length}개 중 ${done}개 끝냄`
}

// 오늘 할 일에서 비켜 둔 상태 (docs/api.md 2.11 todos.state)
const SET_ASIDE = ['SKIPPED', 'POSTPONED']
export const STATE_LABELS = { SKIPPED: '건너뜀', POSTPONED: '내일로 미룸' }

/** 넘어온 할 일 표시: "어제부터" · "3일째" (carry_count = 넘어온 횟수). 오늘 새로 만든 일이면 빈 글자 */
export function carryText(count) {
  if (!count) return ''
  return count === 1 ? '어제부터' : `${count + 1}일째`
}

/** 근거 표시용: 같은 출처 이름은 한 번만. 링크가 있는 것을 먼저 쓴다 */
export function sourceLabels(sources) {
  const seen = new Map()
  for (const s of sources) {
    if (!seen.has(s.source_label) || (!seen.get(s.source_label).url && s.url)) seen.set(s.source_label, s)
  }
  return [...seen.values()].map((s) => ({ label: s.source_label, url: s.url || '', title: s.title }))
}

// 주간 계획 상태 (docs/api.md 2.11 plan.items.state). PLANNED는 표시하지 않는다
export const PLAN_STATE_LABELS = { DONE: '끝냄', SKIPPED: '건너뜀', CARRIED: '다음 주로' }

function md(iso) {
  const [, m, d] = iso.split('-').map(Number)
  return `${m}월 ${d}일`
}

/** 권장 시기 끝 → "12월 13일까지" (오늘이면 "오늘까지"). 계획에서 나오지 않은 할 일(null)이면 빈 글자 */
export function untilText(windowEnd, today) {
  if (!windowEnd) return ''
  return windowEnd === today ? '오늘까지' : `${md(windowEnd)}까지`
}

/** 계획 항목의 권장 시기 → "12월 11일" · "12월 11일 ~ 12월 13일" */
export function windowText(start, end) {
  return start === end ? md(start) : `${md(start)} ~ ${md(end)}`
}

// ── 농사 일지 달력 (REQ-AGT-012) ──────────────────────

/** 'YYYY-MM'을 delta달 옮긴다. shiftMonth('2026-12', 1) → '2027-01' */
export function shiftMonth(month, delta) {
  const [y, m] = month.split('-').map(Number)
  const total = y * 12 + (m - 1) + delta
  return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, '0')}`
}

/**
 * 달력 칸: 일요일 시작 주 단위 배열. 칸은 'YYYY-MM-DD' 또는 그 달이 아니면 null.
 * monthGrid('2026-12') → [[null, '2026-12-01', ...], ...]
 */
export function monthGrid(month) {
  const [y, m] = month.split('-').map(Number)
  const first = new Date(Date.UTC(y, m - 1, 1)).getUTCDay() // 0 = 일요일
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate()
  const cells = Array(first).fill(null)
  for (let d = 1; d <= last; d += 1) cells.push(`${month}-${String(d).padStart(2, '0')}`)
  while (cells.length % 7) cells.push(null)
  const weeks = []
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7))
  return weeks
}

/** 'YYYY-MM' → '2026년 12월' */
export function monthLabel(month) {
  const [y, m] = month.split('-').map(Number)
  return `${y}년 ${m}월`
}

/**
 * 마지막 요청만 반영하게 하는 번호표 (Codex 리뷰 B-6). next()를 부를 때마다 새 번호를 받고,
 * 돌려받은 isCurrent()는 그 뒤에 next()가 다시 불리면 false가 된다.
 */
export function latestOnly() {
  let seq = 0
  return () => {
    const mine = ++seq
    return () => mine === seq
  }
}

/**
 * 고른 내 농사의 전체 일정과 이번 주 계획을 따로 불러온다 (하나가 실패해도 다른 하나는 보인다).
 * 늦게 온 지난 요청의 결과·실패는 반영하지 않는다 (탭을 빨리 바꿨을 때 이전 농사 계획이 덮어쓰거나 로딩이 남지 않게).
 * api: { roadmap(id), plan(id) } · set: { roadmap(res), roadmapError(), plan(plan), planError() }
 */
export function loadFarmDetail(farmId, api, isCurrent, set) {
  return Promise.all([
    api.roadmap(farmId).then(
      (res) => isCurrent() && set.roadmap(res),
      () => isCurrent() && set.roadmapError(),
    ),
    api.plan(farmId).then(
      (res) => isCurrent() && set.plan(res.data.plan),
      () => isCurrent() && set.planError(),
    ),
  ])
}

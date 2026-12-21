import { describe, expect, it } from 'vitest'
import { STAGES, latestOnly, loadFarmDetail, aheadText, canRecommend, carryText, farmBody, sourceLabels, todoProgress, untilText, windowText, shiftMonth, monthGrid, monthLabel } from '@/utils/myfarm'

describe('내 농사 (SCR-019)', () => {
  it('남은 칸 수를 한 달 미만은 일, 그 뒤는 개월로 바꾼다', () => {
    expect(aheadText(1)).toBe('약 10일 뒤')
    expect(aheadText(2)).toBe('약 20일 뒤')
    expect(aheadText(3)).toBe('약 1개월 뒤')
    expect(aheadText(4)).toBe('약 1개월 뒤')
    expect(aheadText(26)).toBe('약 9개월 뒤')
  })

  it('빈 예상 수확량은 null로 보내고, 수정할 때는 품목을 보내지 않는다', () => {
    const form = { item_id: 10, stage: 'SELLING', expected_volume_kg: '' }
    expect(farmBody(form, false)).toEqual({ item_id: 10, stage: 'SELLING', expected_volume_kg: null })
    expect(farmBody({ ...form, expected_volume_kg: 500 }, true)).toEqual({ stage: 'SELLING', expected_volume_kg: 500 })
  })

  it('판매 추천 바로가기는 예측 품목이 판매 중일 때만', () => {
    expect(canRecommend({ is_forecast: true, stage: 'SELLING' })).toBe(true)
    expect(canRecommend({ is_forecast: true, stage: 'GROWING' })).toBe(false)
    expect(canRecommend({ is_forecast: false, stage: 'SELLING' })).toBe(false)
    expect(canRecommend(null)).toBe(false)
  })

  it('단계 선택지는 서버 값 세 가지', () => {
    expect(STAGES.map((s) => s.value)).toEqual(['PREPARE', 'GROWING', 'SELLING'])
  })
})

describe('오늘 할 일 문구', () => {
  it('진행 문구', () => {
    expect(todoProgress([])).toBe('')
    expect(todoProgress([{ done: true }, { done: false }, { done: false }])).toBe('3개 중 1개 끝냄')
    expect(todoProgress([{ done: true }, { done: true }])).toBe('2개 모두 끝냄')
    // 건너뛰거나 미룬 일은 세지 않는다
    expect(todoProgress([{ done: true }, { done: false, state: 'SKIPPED' }, { done: false, state: 'POSTPONED' }])).toBe(
      '1개 모두 끝냄',
    )
    expect(todoProgress([{ done: false, state: 'SKIPPED' }])).toBe('')
  })

  it('넘어온 할 일 표시', () => {
    expect(carryText(0)).toBe('')
    expect(carryText(1)).toBe('어제부터')
    expect(carryText(2)).toBe('3일째')
  })

  it('근거는 출처 이름마다 한 번, 링크 있는 것을 쓴다', () => {
    expect(
      sourceLabels([
        { source_label: '기상특보', url: '', title: 'a' },
        { source_label: '기상특보', url: 'https://w', title: 'b' },
        { source_label: '팜잇 (aT 정산가격)', url: '', title: 'c' },
      ]),
    ).toEqual([
      { label: '기상특보', url: 'https://w', title: 'b' },
      { label: '팜잇 (aT 정산가격)', url: '', title: 'c' },
    ])
  })

  it('주간 계획 권장 시기 문구', () => {
    expect(untilText('2026-12-13', '2026-12-11')).toBe('12월 13일까지')
    expect(untilText('2026-12-11', '2026-12-11')).toBe('오늘까지')
    expect(untilText(null, '2026-12-11')).toBe('')
    expect(windowText('2026-12-11', '2026-12-13')).toBe('12월 11일 ~ 12월 13일')
    expect(windowText('2026-12-11', '2026-12-11')).toBe('12월 11일')
  })

  it('농사 일지 달력: 달 옮기기와 일요일 시작 칸', () => {
    expect(shiftMonth('2026-12', 1)).toBe('2027-01')
    expect(shiftMonth('2026-01', -1)).toBe('2025-12')
    expect(monthLabel('2026-12')).toBe('2026년 12월')
    const weeks = monthGrid('2026-12') // 2026-12-01은 화요일
    expect(weeks[0].slice(0, 3)).toEqual([null, null, '2026-12-01'])
    expect(weeks.flat().filter(Boolean)).toHaveLength(31)
    expect(weeks.every((w) => w.length === 7)).toBe(true)
  })
})

// 내 농사 탭을 빠르게 바꿀 때 (Codex 리뷰 B-6)
function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => ((resolve = res), (reject = rej)))
  return { promise, resolve, reject }
}

describe('내 농사 일정·계획 불러오기', () => {
  function setup() {
    const calls = {}
    const api = {
      roadmap: (id) => (calls[`r${id}`] = deferred()).promise,
      plan: (id) => (calls[`p${id}`] = deferred()).promise,
    }
    const state = { roadmap: null, roadmapError: false, plan: undefined, planError: false }
    const set = {
      roadmap: (r) => (state.roadmap = r),
      roadmapError: () => (state.roadmapError = true),
      plan: (p) => (state.plan = p),
      planError: () => (state.planError = true),
    }
    return { calls, api, state, set, next: latestOnly() }
  }

  it('A에서 B로 바꾼 뒤 A 응답이 늦게 와도 B만 보이고 로딩이 끝난다', async () => {
    const { calls, api, state, set, next } = setup()
    const a = loadFarmDetail(1, api, next(), set)
    const b = loadFarmDetail(2, api, next(), set)
    calls.r2.resolve('B 일정')
    calls.p2.resolve({ data: { plan: 'B 계획' } })
    await b
    calls.r1.resolve('A 일정')
    calls.p1.reject(new Error('늦은 실패'))
    await a
    expect(state).toEqual({ roadmap: 'B 일정', roadmapError: false, plan: 'B 계획', planError: false })
  })

  it('일정이 실패해도 계획은 보인다', async () => {
    const { calls, api, state, set, next } = setup()
    const p = loadFarmDetail(1, api, next(), set)
    calls.r1.reject(new Error('x'))
    calls.p1.resolve({ data: { plan: null } })
    await p
    expect(state).toEqual({ roadmap: null, roadmapError: true, plan: null, planError: false })
  })
})

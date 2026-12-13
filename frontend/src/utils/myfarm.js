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

/** 오늘 할 일 진행 문구: "3개 중 1개 끝냄". 할 일이 없으면 빈 글자 */
export function todoProgress(todos) {
  if (!todos.length) return ''
  const done = todos.filter((t) => t.done).length
  return done === todos.length ? `${todos.length}개 모두 끝냄` : `${todos.length}개 중 ${done}개 끝냄`
}

/** 근거 표시용: 같은 출처 이름은 한 번만. 링크가 있는 것을 먼저 쓴다 */
export function sourceLabels(sources) {
  const seen = new Map()
  for (const s of sources) {
    if (!seen.has(s.source_label) || (!seen.get(s.source_label).url && s.url)) seen.set(s.source_label, s)
  }
  return [...seen.values()].map((s) => ({ label: s.source_label, url: s.url || '', title: s.title }))
}

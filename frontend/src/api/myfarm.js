import http from './http'

// 내 농사 API (docs/api.md 2.11, 회원 전용). 내 농사 = 회원이 실제로 키우는 품목 하나 (REQ-AGT-001).
// 내 농사 모양: { id, item_id, item_name, is_forecast, stage, stage_label, expected_volume_kg, created_at }

/** 내 농사 목록 GET /api/farms (등록한 순서, 최대 5개) */
export async function fetchFarms() {
  const res = await http.get('/farms')
  return res.data.data
}

/** 내 농사 등록 POST /api/farms. body: { item_id, stage, expected_volume_kg }. 이미 등록한 품목이면 409 CONFLICT */
export async function createFarm(body) {
  const res = await http.post('/farms', body)
  return res.data.data
}

/** 내 농사 수정 PATCH /api/farms/{id}. 단계와 예상 수확량만 바뀐다 */
export async function updateFarm(id, body) {
  const res = await http.patch(`/farms/${id}`, body)
  return res.data.data
}

/** 내 농사 삭제 DELETE /api/farms/{id} */
export async function deleteFarm(id) {
  await http.delete(`/farms/${id}`)
}

/**
 * 전체 일정 GET /api/farms/{id}/roadmap (REQ-AGT-002).
 * 반환: { data: { farm, available, now: [{ task, kind, period }], upcoming: [{ task, kind, period, slots_ahead }] },
 *        meta: { today, source, license, message? } }
 */
export async function fetchRoadmap(id) {
  const res = await http.get(`/farms/${id}/roadmap`)
  return res.data
}

/**
 * 이번 주 계획 GET /api/farms/{id}/plan (REQ-AGT-011). 저장된 것만 읽는다 (그 주 첫 오늘 할 일을 만들 때 함께 만든다).
 * 반환: { data: { farm, plan: { week_start, week_end, status, summary, created_at,
 *          items: [{ id, title, reason, sources, window_start, window_end, state, carried_count }] } | null }, meta: { today } }
 */
export async function fetchPlan(id) {
  const res = await http.get(`/farms/${id}/plan`)
  return res.data
}

/**
 * 농사 일지 달력 GET /api/farms/{id}/log?month=YYYY-MM (REQ-AGT-012). month를 비우면 이번 달.
 * 반환: { data: { farm, month, days: [{ date, done: [{ title, task_key }], skipped: [...],
 *          missed: [{ title, state, carried }], open: [{ title, state }] }] }, meta: { today } }
 */
export async function fetchFarmLog(id, month) {
  const res = await http.get(`/farms/${id}/log`, { params: month ? { month } : {} })
  return res.data
}

/**
 * 오늘 할 일 GET /api/briefs/today (REQ-AGT-003). 저장된 것만 읽는다.
 * 반환: { data: [{ farm, brief: { date, status, summary, created_at, todos: [{ id, title, reason, sources, done, done_at, state, carry_count, prompt, window_end }] } | null }],
 *        meta: { today, disclaimer } }
 */
export async function fetchTodayBriefs() {
  const res = await http.get('/briefs/today')
  return res.data
}

/** 오늘 할 일 만들기 POST /api/farms/{id}/brief. 오늘 것이 없을 때만 새로 만든다 (수 초 걸린다) */
export async function createBrief(farmId) {
  const res = await http.post(`/farms/${farmId}/brief`, null, { timeout: 60000 })
  return res.data.data
}

/** 할 일 체크·체크 취소 PATCH /api/todos/{id} (REQ-AGT-004) */
export async function setTodoDone(id, done) {
  const res = await http.patch(`/todos/${id}`, { done })
  return res.data.data
}

/**
 * 할 일 상태 바꾸기 PATCH /api/todos/{id} (REQ-AGT-010). state: OPEN · DONE · SKIPPED(건너뜀) · POSTPONED(내일로 미룸).
 * 끝냄·건너뜀은 농사 일지에 남는다. 반환: 할 일 한 건 { id, ..., state, carry_count, prompt }
 */
export async function setTodoState(id, state) {
  const res = await http.patch(`/todos/${id}`, { state })
  return res.data.data
}

/**
 * 할 일 방법 설명 POST /api/todos/{id}/explain (REQ-AGT-006). 채팅 하루 한도 1회를 쓴다 (다시 누르면 저장된 설명, 한도 안 씀).
 * 반환: { todo_id, title, explanation | null, message?, terms: [{ term, definition, source, url }],
 *        sources: [{ n, title, source_label, url, source_type }], cached, disclaimer }
 */
export async function explainTodo(id) {
  const res = await http.post(`/todos/${id}/explain`, null, { timeout: 60000 })
  return res.data.data
}

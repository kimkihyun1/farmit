import http from './http'

/** 운영 현황 GET /api/ops/collect-status (docs/api.md 2.13, 관리자 전용). 반환: { data, meta } */
export async function fetchCollectStatus() {
  const res = await http.get('/ops/collect-status')
  return res.data
}

/** 회원 목록 GET /api/ops/members. params: { q, status, page, size }. 반환: { data, meta } */
export async function fetchMembers(params) {
  const res = await http.get('/ops/members', { params })
  return res.data
}

/** 이용 정지(false)·해제(true) PATCH /api/ops/members/{id} */
export async function setMemberActive(id, isActive) {
  await http.patch(`/ops/members/${id}`, { is_active: isActive })
}

import http from './http'

/** 운영 현황 GET /api/ops/collect-status (docs/api.md 2.13, 관리자 전용). 반환: { data, meta } */
export async function fetchCollectStatus() {
  const res = await http.get('/ops/collect-status')
  return res.data
}

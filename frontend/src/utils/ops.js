// 운영 현황 화면(SCR-023)의 문구·모양 계산. 화면과 따로 두어 테스트한다.

const STATUS = {
  success: { label: '성공', badge: 'badge badge--primary' },
  partial: { label: '일부 실패', badge: 'badge badge--danger' },
  fail: { label: '실패', badge: 'badge badge--danger' },
}

/** 수집 결과 배지 { label, badge }. 모르는 값은 그대로 보여 준다 */
export function runStatus(status) {
  return STATUS[status] ?? { label: status, badge: 'badge' }
}

/** 한도 대비 사용률(%). 조금이라도 썼으면 0%로 보이지 않게 1 이상, 다 쓰기 전에는 100이 되지 않게 99 이하 */
export function usagePercent(used, limit) {
  if (used <= 0) return 0
  if (used >= limit) return 100
  return Math.min(99, Math.max(1, Math.round((used / limit) * 100)))
}

/** 한도의 80%부터 주의 표시 */
export const isUsageHigh = (used, limit) => used >= limit * 0.8

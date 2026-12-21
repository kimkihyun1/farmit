// 커뮤니티 게시판 (docs/screens.md SCR-020~022, docs/api.md 2.12).
// code = API의 board 값, slug = 주소(/community/free), title = 화면 제목.
export const BOARD_LIST = [
  {
    code: 'FREE',
    slug: 'free',
    label: '자유',
    title: '자유 게시판',
    description: '농사 이야기, 궁금한 점, 경험을 자유롭게 나누는 곳입니다.',
  },
  {
    code: 'SUGGEST',
    slug: 'suggest',
    label: '건의사항',
    title: '건의사항',
    description: '팜잇을 쓰면서 불편했던 점이나 바라는 점을 남겨 주세요. 운영자가 확인하고 처리 상태를 알려 드립니다.',
  },
]

export const BOARDS = Object.fromEntries(BOARD_LIST.map((b) => [b.code, b]))

// 건의사항 처리 상태 (서버 값). 반영만 강조색 배지, 나머지는 중립 배지 (ui.css .badge, 강조색 절제)
export const STATUSES = [
  { value: 'RECEIVED', label: '접수' },
  { value: 'REVIEWING', label: '검토 중' },
  { value: 'DONE', label: '반영' },
  { value: 'HOLD', label: '보류' },
]

/** 상태 배지 클래스 */
export function statusClass(status) {
  return status === 'DONE' ? 'badge badge--primary' : 'badge'
}

export const LIMITS = { title: 100, content: 5000, comment: 1000, answer: 2000 }

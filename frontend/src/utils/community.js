import { BOARDS } from '@/constants/community'

/** 게시판·화면 종류로 라우트 이름. kind: '' (목록) · 'post' · 'write' · 'edit' */
export function boardRoute(board, kind = '') {
  const slug = BOARDS[board].slug
  return kind ? `community-${slug}-${kind}` : `community-${slug}`
}

/** 전체 쪽 수 (글이 없어도 1쪽) */
export function pageCount(total, size) {
  return Math.max(1, Math.ceil(total / size))
}

/** 페이지 번호 버튼에 보일 번호들. 지금 쪽 앞뒤로 최대 width개씩 (예: 1~5, 3~7) */
export function pageWindow(page, pages, width = 2) {
  const start = Math.max(1, Math.min(page - width, pages - width * 2))
  const end = Math.min(pages, start + width * 2)
  return Array.from({ length: end - start + 1 }, (_, i) => start + i)
}

/** 주소의 ?page= 값을 쪽 번호로 (잘못되면 1) */
export function pageFromQuery(value) {
  const n = Number(value)
  return Number.isInteger(n) && n >= 1 ? n : 1
}

/** 글을 쓴 뒤 고쳤는지 (저장 시각 차이 1분 이상. 같은 요청 안의 몇 ms 차이는 무시) */
export function isEdited(post) {
  return new Date(post.updated_at) - new Date(post.created_at) >= 60 * 1000
}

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

/** 글쓴이가 제목·본문을 고쳤는지. 서버가 원문을 실제로 바꿀 때만 edited_at을 채운다 (관리자 답변·상태는 해당 없음) */
export function isEdited(post) {
  return !!post.edited_at
}

/**
 * 마지막 요청만 반영하게 하는 번호표. next()를 부를 때마다 새 번호를 받고,
 * 돌려받은 isCurrent()는 그 뒤에 next()가 다시 불리면 false가 된다 (글을 빨리 옮겨 다닐 때 늦은 응답 무시).
 */
export function latestOnly() {
  let seq = 0
  return () => {
    const mine = ++seq
    return () => mine === seq
  }
}

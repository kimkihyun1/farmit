import http from './http'

// 커뮤니티 API (docs/api.md 2.12). 읽기는 비회원도, 쓰기는 회원만(401은 인터셉터가 로그인으로 보낸다).
// 남의 글·댓글을 고치거나 지우면 403 FORBIDDEN.

/** 글 목록 GET /api/community/posts. 반환: { data: [...], meta: { page, size, total } } 최신순 */
export async function fetchPosts({ board, page = 1, size = 20 }) {
  const res = await http.get('/community/posts', { params: { board, page, size } })
  return res.data
}

/** 글 상세 (댓글 포함) GET /api/community/posts/{id} */
export async function fetchPost(id) {
  const res = await http.get(`/community/posts/${id}`)
  return res.data.data
}

/** 글 쓰기 POST /api/community/posts. body: { board, title, content }. 반환: 글 상세 */
export async function createPost(body) {
  const res = await http.post('/community/posts', body)
  return res.data.data
}

/** 글 수정 PATCH /api/community/posts/{id}. body: { title, content } */
export async function updatePost(id, body) {
  const res = await http.patch(`/community/posts/${id}`, body)
  return res.data.data
}

/** 글 삭제 DELETE /api/community/posts/{id} (댓글도 같이 지워진다) */
export async function deletePost(id) {
  await http.delete(`/community/posts/${id}`)
}

/** 건의사항 상태·답변 PATCH /api/community/posts/{id}/answer (관리자). body: { status?, answer? } */
export async function answerPost(id, body) {
  const res = await http.patch(`/community/posts/${id}/answer`, body)
  return res.data.data
}

/** 댓글 쓰기 POST /api/community/posts/{id}/comments. 반환: 댓글 하나 */
export async function createComment(postId, content) {
  const res = await http.post(`/community/posts/${postId}/comments`, { content })
  return res.data.data
}

/** 댓글 삭제 DELETE /api/community/comments/{id} */
export async function deleteComment(id) {
  await http.delete(`/community/comments/${id}`)
}

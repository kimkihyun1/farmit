import { onScopeDispose, ref, watch } from 'vue'
import { fieldErrors } from '@/api/interceptors'
import { boardRoute, latestOnly } from '@/utils/community'

/**
 * SCR-021 글 상세의 상태와 요청 (CommunityPostView가 쓴다. 테스트가 응답 순서를 정해 부를 수 있게 화면에서 뺐다).
 * props: { board, id } (라우트 props) · api: { fetchPost, deletePost, createComment, deleteComment, answerPost }
 * router: replace만 쓴다 · confirm: 삭제 확인 (기본 window.confirm)
 *
 * 글을 열 때마다(게시판·글 번호가 바뀔 때마다) 새 "화면 번호표"를 받는다 (Codex 2차 리뷰 C2-1).
 * 조회·댓글·삭제·답변 저장은 요청할 때의 번호표를 들고 있다가, 응답이 왔을 때 화면이 바뀌었으면 아무것도 바꾸지 않는다.
 * 글 번호가 아니라 번호표로 보므로 A → B → A로 돌아와도 처음 A의 늦은 응답은 버린다.
 * 같은 화면 안의 조회와 저장은 같은 번호표라 서로를 무효로 만들지 않는다.
 */
export function usePostPage(props, { api, router, confirm = (message) => window.confirm(message) }) {
  const post = ref(null)
  const loading = ref(false)
  const errorMessage = ref('')
  const actionError = ref('')
  const comment = ref('')
  const commentError = ref('')
  const commenting = ref(false)
  const answerForm = ref({ status: null, answer: '' })
  const answerSaving = ref(false)
  const answerMessage = ref('')

  const nextScreen = latestOnly()
  let onScreen = () => false
  // 화면(부품)이 닫히면 번호표를 한 번 더 넘겨, 진행 중인 요청의 늦은 응답이 화면을 옮기거나 상태를 바꾸지 않게 한다 (3차 리뷰 C3-1)
  onScopeDispose(() => nextScreen())

  async function load() {
    const alive = nextScreen()
    onScreen = alive
    // 다른 글로 옮기면 이전 글의 본문·권한 버튼·입력·메시지·진행 중 표시를 먼저 지운다
    post.value = null
    loading.value = true
    errorMessage.value = ''
    actionError.value = ''
    comment.value = ''
    commentError.value = ''
    commenting.value = false
    answerForm.value = { status: null, answer: '' }
    answerSaving.value = false
    answerMessage.value = ''
    try {
      const data = await api.fetchPost(props.id)
      if (!alive()) return // 그사이 다른 글로 옮겼다: 늦게 온 응답은 버린다
      if (data.board !== props.board) {
        // 다른 게시판 주소로 들어오면 그 글의 게시판 주소로 바꾼다 (board가 바뀌어 watch가 다시 불러온다, 리뷰 C-4)
        router.replace({ name: boardRoute(data.board, 'post'), params: { id: data.id } })
        return
      }
      post.value = data
      answerForm.value = { status: data.status, answer: data.answer ?? '' }
    } catch (e) {
      if (!alive()) return
      errorMessage.value = e.apiError?.status === 404 ? '없거나 지워진 글입니다.' : '글을 불러오지 못했습니다.'
    } finally {
      if (alive()) loading.value = false
    }
  }

  async function removePost() {
    if (!confirm('이 글을 삭제할까요? 댓글도 함께 지워지고 되돌릴 수 없습니다.')) return
    const alive = onScreen
    const board = props.board
    actionError.value = ''
    try {
      await api.deletePost(props.id)
      if (alive()) router.replace({ name: boardRoute(board) }) // 다른 글로 옮겼으면 화면을 끌고 가지 않는다
    } catch (e) {
      if (alive()) actionError.value = e.apiError?.message || '삭제하지 못했습니다.'
    }
  }

  // 댓글 (REQ-COM-003)
  async function addComment() {
    const alive = onScreen
    commentError.value = ''
    if (!comment.value.trim()) {
      commentError.value = '댓글을 입력해 주세요.'
      return
    }
    commenting.value = true
    try {
      const c = await api.createComment(props.id, comment.value)
      if (!alive()) return
      post.value.comments.push(c)
      comment.value = ''
    } catch (e) {
      if (alive()) commentError.value = fieldErrors(e).content?.[0] || e.apiError?.message || '댓글을 올리지 못했습니다.'
    } finally {
      if (alive()) commenting.value = false
    }
  }

  async function removeComment(c) {
    if (!confirm('이 댓글을 삭제할까요?')) return
    const alive = onScreen
    actionError.value = ''
    try {
      await api.deleteComment(c.id)
      if (alive()) post.value.comments = post.value.comments.filter((x) => x.id !== c.id)
    } catch (e) {
      if (alive()) actionError.value = e.apiError?.message || '댓글을 삭제하지 못했습니다.'
    }
  }

  // 건의사항 상태·답변 (REQ-COM-004, 관리자만)
  async function saveAnswer() {
    const alive = onScreen
    answerSaving.value = true
    answerMessage.value = ''
    try {
      const data = await api.answerPost(props.id, answerForm.value)
      if (!alive()) return // 다른 글로 옮겼으면 그 글을 이 응답으로 덮어쓰지 않는다
      // 답변 API가 바꾸는 것만 반영한다. 글 전체를 바꾸면 그사이 단·지운 댓글이 응답 시점 것으로 되돌아간다 (3차 리뷰 C3-2)
      const { status, status_label, answer, answered_at, updated_at } = data
      Object.assign(post.value, { status, status_label, answer, answered_at, updated_at })
      answerMessage.value = '저장했습니다.'
    } catch (e) {
      if (!alive()) return
      const d = fieldErrors(e)
      answerMessage.value = d.answer?.[0] || d.status?.[0] || e.apiError?.message || '저장하지 못했습니다.'
    } finally {
      if (alive()) answerSaving.value = false
    }
  }

  // 글 번호나 게시판 주소가 바뀌면 다시 불러온다
  watch(() => [props.board, props.id], load, { immediate: true })

  return {
    post,
    loading,
    errorMessage,
    actionError,
    comment,
    commentError,
    commenting,
    answerForm,
    answerSaving,
    answerMessage,
    removePost,
    addComment,
    removeComment,
    saveAnswer,
  }
}

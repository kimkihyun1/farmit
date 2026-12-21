import { effectScope, nextTick, reactive } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { usePostPage } from '@/components/community/usePostPage'
import { useWritePage } from '@/components/community/useWritePage'

// 글 상세·쓰기 화면이 쓰는 상태 묶음을 그대로 돌리고, 응답 순서를 정해 늦은 응답을 흉내 낸다 (Codex 2차 리뷰 C2-1·C2-3).

function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => ((resolve = res), (reject = rej)))
  return { promise, resolve, reject }
}
const flush = async () => {
  for (let i = 0; i < 5; i++) await nextTick()
}

/** 부를 때마다 새 deferred를 만들어 calls[이름]에 쌓는 가짜 API */
function fakeApi(names) {
  const calls = {}
  const api = {}
  for (const n of names) {
    calls[n] = []
    api[n] = vi.fn((...args) => {
      const d = deferred()
      calls[n].push({ args, ...d })
      return d.promise
    })
  }
  return { api, calls }
}

const post = (id, extra = {}) => ({ id, board: 'SUGGEST', title: `${id}번 글`, status: 'RECEIVED', answer: null, comments: [], ...extra })

let scope
afterEach(() => scope?.stop())

function openPost(props) {
  const { api, calls } = fakeApi(['fetchPost', 'deletePost', 'createComment', 'deleteComment', 'answerPost'])
  const router = { replace: vi.fn() }
  scope = effectScope()
  const page = scope.run(() => usePostPage(props, { api, router, confirm: () => true }))
  return { page, api, calls, router }
}

describe('글 상세: 다른 글로 옮긴 뒤 온 앞 글의 응답', () => {
  async function onSecond() {
    const props = reactive({ board: 'SUGGEST', id: 1 })
    const t = openPost(props)
    t.calls.fetchPost[0].resolve(post(1))
    await flush()
    return { props, ...t }
  }
  async function moveTo2(t) {
    t.props.id = 2
    await flush()
    t.calls.fetchPost[1].resolve(post(2))
    await flush()
  }

  it('1번 답변 저장 중 2번으로 옮기면, 늦게 온 1번 응답이 2번 글을 덮어쓰지 않는다', async () => {
    const t = await onSecond()
    t.page.saveAnswer()
    await moveTo2(t)
    t.calls.answerPost[0].resolve(post(1, { status: 'DONE', answer: '1번 답변' }))
    await flush()
    expect(t.page.post.value.id).toBe(2)
    expect([t.page.answerMessage.value, t.page.answerSaving.value]).toEqual(['', false])
  })

  it('앞 글의 댓글 등록·삭제 응답이 지금 글 댓글에 들어가지 않는다', async () => {
    const t = await onSecond()
    t.page.post.value.comments.push({ id: 7, content: '1번 댓글' })
    t.page.comment.value = '늦게 갈 댓글'
    t.page.addComment()
    t.page.removeComment({ id: 7 })
    await moveTo2(t)
    expect(t.page.commenting.value).toBe(false) // 옮기면 진행 중 표시도 처음으로
    t.calls.createComment[0].resolve({ id: 9, content: '늦게 갈 댓글' })
    t.calls.deleteComment[0].resolve()
    await flush()
    expect(t.page.post.value.comments).toEqual([])
    expect(t.page.comment.value).toBe('')
  })

  it('앞 요청이 실패해도 지금 화면에 오류가 뜨지 않고, 앞 글 삭제가 끝나도 화면을 옮기지 않는다', async () => {
    const t = await onSecond()
    t.page.saveAnswer()
    t.page.removePost()
    await moveTo2(t)
    t.calls.answerPost[0].reject({ apiError: { status: 400, message: '앞 글 오류' } })
    t.calls.deletePost[0].resolve()
    await flush()
    expect([t.page.answerMessage.value, t.page.actionError.value]).toEqual(['', ''])
    expect(t.router.replace).not.toHaveBeenCalled()
  })

  it('A → B → A로 돌아와도 처음 A의 늦은 응답은 버린다', async () => {
    const t = await onSecond()
    t.page.saveAnswer()
    await moveTo2(t)
    t.props.id = 1
    await flush()
    t.calls.fetchPost[2].resolve(post(1, { title: '다시 연 1번' }))
    await flush()
    t.calls.answerPost[0].resolve(post(1, { title: '처음 1번의 늦은 응답' }))
    await flush()
    expect(t.page.post.value.title).toBe('다시 연 1번')
  })

  it('지금 화면의 저장은 그대로 된다 (조회와 저장이 서로 무효로 만들지 않는다)', async () => {
    const t = await onSecond()
    t.page.saveAnswer()
    t.calls.answerPost[0].resolve(post(1, { status: 'DONE', answer: '답변' }))
    await flush()
    expect([t.page.post.value.answer, t.page.answerMessage.value]).toEqual(['답변', '저장했습니다.'])
    t.page.removePost()
    t.calls.deletePost[0].resolve()
    await flush()
    expect(t.router.replace).toHaveBeenCalledWith({ name: 'community-suggest' })
  })

  it('다른 게시판 주소로 열면 그 글의 게시판 주소로 바꾼다', async () => {
    const t = openPost(reactive({ board: 'FREE', id: 1 }))
    t.calls.fetchPost[0].resolve(post(1))
    await flush()
    expect(t.router.replace).toHaveBeenCalledWith({ name: 'community-suggest-post', params: { id: 1 } })
    expect(t.page.post.value).toBeNull()
  })
})

function openWrite(props) {
  const { api, calls } = fakeApi(['fetchPost', 'createPost', 'updatePost'])
  const router = { replace: vi.fn(), push: vi.fn() }
  scope = effectScope()
  const page = scope.run(() => useWritePage(props, { api, router }))
  return { page, api, calls, router }
}

describe('글 쓰기·수정: 화면이 바뀐 뒤 온 앞 화면의 응답', () => {
  it('수정 글을 읽는 중에 새 글쓰기로 오면 로딩이 끝나고, 늦은 응답이 빈 폼을 채우지 않는다', async () => {
    const props = reactive({ board: 'FREE', id: 3 })
    const t = openWrite(props)
    expect(t.page.loading.value).toBe(true)
    props.id = null
    await flush()
    expect(t.page.loading.value).toBe(false)
    t.calls.fetchPost[0].resolve({ id: 3, board: 'FREE', title: '옛 제목', content: '옛 본문', is_mine: true })
    await flush()
    expect([t.page.form.title, t.page.form.content, t.page.loading.value, t.page.blocked.value]).toEqual(['', '', false, ''])
  })

  it('다른 글·다른 게시판 수정으로 옮기면 그 글만 보이고, 남의 글은 막는다', async () => {
    const props = reactive({ board: 'FREE', id: 3 })
    const t = openWrite(props)
    props.board = 'SUGGEST'
    props.id = 4
    await flush()
    t.calls.fetchPost[1].resolve({ id: 4, board: 'SUGGEST', title: '4번', content: '본문', is_mine: false })
    t.calls.fetchPost[0].resolve({ id: 3, board: 'FREE', title: '3번', content: '본문', is_mine: true })
    await flush()
    expect([t.page.form.title, t.page.blocked.value]).toEqual(['4번', '내가 쓴 글만 고칠 수 있습니다.'])
  })

  it('저장 중에 다른 화면으로 옮기면 앞 저장이 끝나도 화면을 옮기지 않고, 실패도 띄우지 않는다', async () => {
    const props = reactive({ board: 'FREE', id: null })
    const t = openWrite(props)
    t.page.form.title = '제목'
    t.page.form.content = '본문'
    t.page.save()
    t.page.save() // 두 번째 저장은 실패시켜 본다
    props.board = 'SUGGEST'
    await flush()
    expect(t.page.saving.value).toBe(false)
    t.calls.createPost[0].resolve({ id: 5, board: 'FREE' })
    t.calls.createPost[1].reject({ apiError: { status: 400, code: 'X', message: '앞 화면 오류' } })
    await flush()
    expect(t.router.replace).not.toHaveBeenCalled()
    expect([t.page.message.value, t.page.saving.value]).toEqual(['', false])
  })

  it('지금 화면의 저장은 글의 실제 게시판 상세로 간다', async () => {
    const t = openWrite(reactive({ board: 'FREE', id: null }))
    t.page.form.title = '제목'
    t.page.form.content = '본문'
    t.page.save()
    t.calls.createPost[0].resolve({ id: 6, board: 'FREE' })
    await flush()
    expect(t.router.replace).toHaveBeenCalledWith({ name: 'community-free-post', params: { id: 6 } })
  })
})

// Codex 3차 리뷰 C3-1: 화면(부품)이 닫힌 뒤 온 응답 — scope.stop()이 화면 종료다
describe('화면을 닫은 뒤 온 앞 응답', () => {
  it('글 등록·수정 응답이 와도 화면을 옮기지 않는다', async () => {
    for (const id of [null, 3]) {
      const t = openWrite(reactive({ board: 'FREE', id }))
      if (id) {
        t.calls.fetchPost[0].resolve({ id: 3, board: 'FREE', title: '제목', content: '본문', is_mine: true })
        await flush()
      }
      t.page.form.title = '제목'
      t.page.form.content = '새 본문'
      t.page.save()
      scope.stop()
      ;(id ? t.calls.updatePost : t.calls.createPost)[0].resolve({ id: id ?? 5, board: 'FREE' })
      await flush()
      expect(t.router.replace).not.toHaveBeenCalled() // 닫힌 화면의 상태(saving 등)도 바꾸지 않는다
    }
  })

  it('글 삭제 응답과 다른 게시판 조회 응답이 와도 화면을 옮기지 않고, 실패 메시지도 바꾸지 않는다', async () => {
    const t = openPost(reactive({ board: 'SUGGEST', id: 1 }))
    t.calls.fetchPost[0].resolve(post(1))
    await flush()
    t.page.removePost()
    t.page.saveAnswer()
    scope.stop()
    t.calls.deletePost[0].resolve()
    t.calls.answerPost[0].reject({ apiError: { status: 400, message: '늦은 오류' } })
    await flush()
    expect(t.router.replace).not.toHaveBeenCalled()
    expect(t.page.answerMessage.value).toBe('')

    const u = openPost(reactive({ board: 'FREE', id: 1 }))
    scope.stop()
    u.calls.fetchPost[0].resolve(post(1)) // 실제로는 건의사항 글: 주소 교정 대상
    await flush()
    expect(u.router.replace).not.toHaveBeenCalled()
    expect(u.page.post.value).toBeNull()
  })

  it('화면이 열려 있으면 저장·삭제 뒤 이동은 그대로 된다', async () => {
    const t = openWrite(reactive({ board: 'FREE', id: null }))
    t.page.form.title = '제목'
    t.page.form.content = '본문'
    t.page.save()
    t.calls.createPost[0].resolve({ id: 8, board: 'FREE' })
    await flush()
    expect(t.router.replace).toHaveBeenCalledWith({ name: 'community-free-post', params: { id: 8 } })
  })
})

// Codex 3차 리뷰 C3-2: 답변 저장 응답은 상태·답변만 바꾸고 댓글·원문은 그대로 둔다
describe('답변 저장과 댓글이 겹칠 때', () => {
  async function opened(extra = {}) {
    const t = openPost(reactive({ board: 'SUGGEST', id: 1 }))
    t.calls.fetchPost[0].resolve(post(1, { content: '원문', edited_at: '2026-12-21T10:00:00+09:00', ...extra }))
    await flush()
    return t
  }
  const answered = (extra = {}) =>
    post(1, {
      status: 'DONE',
      status_label: '반영',
      answer: '답변',
      answered_at: '2026-12-21T11:00:00+09:00',
      updated_at: '2026-12-21T11:00:00+09:00',
      title: '서버 응답의 제목',
      content: '서버 응답의 본문',
      edited_at: null,
      comments: [],
      ...extra,
    })

  it('답변 저장 중 단 댓글이 늦은 답변 응답에 지워지지 않는다', async () => {
    const t = await opened()
    t.page.saveAnswer()
    t.page.comment.value = '새 댓글'
    t.page.addComment()
    t.calls.createComment[0].resolve({ id: 9, content: '새 댓글' })
    await flush()
    t.calls.answerPost[0].resolve(answered()) // 댓글 0개일 때 만든 응답
    await flush()
    const p = t.page.post.value
    expect(p.comments.map((c) => c.id)).toEqual([9])
    expect([p.status, p.status_label, p.answer, p.answered_at]).toEqual(['DONE', '반영', '답변', '2026-12-21T11:00:00+09:00'])
  })

  it('답변 저장 중 지운 댓글이 늦은 답변 응답으로 되살아나지 않는다', async () => {
    const t = await opened({ comments: [{ id: 7, content: '지울 댓글' }] })
    t.page.saveAnswer()
    t.page.removeComment({ id: 7 })
    t.calls.deleteComment[0].resolve()
    await flush()
    t.calls.answerPost[0].resolve(answered({ comments: [{ id: 7, content: '지울 댓글' }] }))
    await flush()
    expect(t.page.post.value.comments).toEqual([])
    expect(t.page.post.value.status).toBe('DONE')
  })

  it('답변만 저장해도 제목·본문·수정 시각·댓글은 그대로다', async () => {
    const t = await opened({ comments: [{ id: 1, content: '있던 댓글' }] })
    t.page.saveAnswer()
    t.calls.answerPost[0].resolve(answered())
    await flush()
    const p = t.page.post.value
    expect([p.title, p.content, p.edited_at, p.comments.length]).toEqual(['1번 글', '원문', '2026-12-21T10:00:00+09:00', 1])
    expect([p.answer, p.updated_at]).toEqual(['답변', '2026-12-21T11:00:00+09:00'])
  })

  it('답변을 비워 지우면 답변과 답변 시각만 비운다', async () => {
    const t = await opened({ answer: '옛 답변', answered_at: '2026-12-20T09:00:00+09:00', comments: [{ id: 1 }] })
    t.page.answerForm.value.answer = ''
    t.page.saveAnswer()
    t.calls.answerPost[0].resolve(answered({ answer: null, answered_at: null }))
    await flush()
    const p = t.page.post.value
    expect([p.answer, p.answered_at, p.comments.length]).toEqual([null, null, 1])
  })
})

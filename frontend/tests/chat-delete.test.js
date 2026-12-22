import { createPinia, setActivePinia } from 'pinia'
import { createRenderer, nextTick, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// 채팅 화면의 삭제·더 보기·대화 열기·보내기가 겹칠 때 (REQ-CHT-008, Codex 리뷰 2·3번, 사진 지연 저장).
// 새 테스트 도구 없이 실제 ChatView.vue의 setup을 Vue의 createRenderer로 돌리고(화면은 그리지 않는다),
// 가짜 서버의 응답을 붙잡아 두었다가 원하는 순서로 푼다. 응답 내용은 진짜 서버처럼 "요청한 순간"의 값이다.

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), currentRoute: { value: { fullPath: '/chat' } } }),
}))
vi.mock('@/api/chat', () => ({
  fetchChatSessions: vi.fn(), fetchChatSession: vi.fn(), deleteChatSession: vi.fn(), sendChatMessage: vi.fn(),
}))
vi.mock('@/api/http', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }))
vi.mock('@/utils/image', async (original) => ({ ...(await original()), thumbnailDataUrl: vi.fn() }))

import * as api from '@/api/chat'
import { PHOTO_PREFIX, loadChatPhoto, saveChatPhoto } from '@/utils/chat'
import { thumbnailDataUrl } from '@/utils/image'

const flush = async () => {
  for (let i = 0; i < 12; i++) await nextTick()
}
const apiError = (status) => ({ apiError: { status } })

let ids // 서버에 있는 대화 id (최근 순)
let held // 붙잡아 둔 응답 { list: [], open: [], delete: [], send: [], thumb: [] }
let hold // 붙잡을 요청 종류
let apps // 연 탭들
let vm // 첫 탭의 화면
let auth // 첫 탭의 로그인 상태

/** 답을 바로 주거나(기본), hold에 든 종류면 held에 쌓아 두고 release()할 때 준다 */
function answer(kind, make) {
  if (!hold.has(kind)) return new Promise((resolve) => resolve(make()))
  return new Promise((resolve, reject) => {
    let value, error
    try {
      value = make()
    } catch (e) {
      error = e
    }
    held[kind].push({ release: () => (error ? reject(error) : resolve(value)), fail: reject })
  })
}
const row = (id) => ({ id, title: `대화 ${id}`, created_at: '2026-12-22T09:00:00+09:00' })
const range = (from, to) => Array.from({ length: from - to + 1 }, (_, i) => from - i) // 40..1

async function open(count) {
  ids = range(count, 1)
  ;({ vm, auth } = await openTab())
}

/** 탭 하나를 연다. 화면·저장소 코드를 새로 읽어 탭마다(테스트마다) 모듈 안 상태가 따로다. localStorage와 서버만 함께 쓴다 */
async function openTab() {
  vi.resetModules()
  const { default: ChatView } = await import('@/views/ChatView.vue')
  const { useAuthStore } = await import('@/stores/auth')
  const noop = () => {}
  const node = () => ({})
  const { createApp } = createRenderer({
    insert: noop, remove: noop, patchProp: noop, setText: noop, setElementText: noop, parentNode: () => null, nextSibling: () => null,
    createElement: node, createText: node, createComment: node,
  })
  const app = createApp({ ...ChatView, render: () => null })
  const pinia = createPinia()
  setActivePinia(pinia)
  app.use(pinia)
  app.provide(ssrContextKey, {}) // vitest는 .vue를 서버 렌더링용으로 바꿔 읽어 이 값을 찾는다
  const tabAuth = useAuthStore()
  tabAuth.user = { username: 'u', chat_remaining_today: 20 }
  const tab = { vm: app.mount({}).$.setupState, auth: tabAuth }
  apps.push(app)
  await flush()
  return tab
}

const shownIds = () => vm.sessions.map((s) => s.id)
const hasMore = () => vm.sessions.length < vm.sessionsTotal // 템플릿의 "더 보기" 조건
const remove = (id) => vm.removeSession(vm.sessions.find((s) => s.id === id) ?? row(id))
const contents = () => vm.messages.map((m) => m.content)
async function ask(text) {
  vm.question = text
  vm.onKeydown({ key: 'Enter', shiftKey: false, isComposing: false, preventDefault() {} }) // Enter와 버튼은 같은 send()를 쓴다
  await flush()
}
async function release(kind, i = 0) {
  held[kind].splice(i, 1)[0].release()
  await flush()
}

beforeEach(() => {
  apps = []
  held = { list: [], open: [], delete: [], send: [], thumb: [] }
  hold = new Set()
  const store = new Map()
  vi.stubGlobal('localStorage', {
    getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k),
  })
  vi.stubGlobal('window', { confirm: vi.fn(() => true), history: { state: {} } })
  vi.clearAllMocks()
  api.fetchChatSessions.mockImplementation((page, size) => answer('list', () => ({
    data: ids.slice((page - 1) * size, page * size).map(row), meta: { page, size, total: ids.length },
  })))
  api.fetchChatSession.mockImplementation((id) => answer('open', () => {
    if (!ids.includes(id)) throw apiError(404)
    return { ...row(id), messages: [{ role: 'user', content: `${id}번 질문` }] }
  }))
  api.deleteChatSession.mockImplementation((id) => answer('delete', () => {
    if (!ids.includes(id)) throw apiError(404)
    ids = ids.filter((x) => x !== id)
  }))
  api.sendChatMessage.mockImplementation((body, { onEvent }) => {
    const id = body.session_id ?? Math.max(0, ...ids) + 1
    if (!body.session_id) ids = [id, ...ids]
    onEvent('session', { session_id: id, remaining_today: 19 })
    return answer('send', () => onEvent('done', { answer: '답', sources: [], intent_label: '재배 상담' }))
  })
  thumbnailDataUrl.mockImplementation((d) => answer('thumb', () => `small:${d}`))
})
afterEach(() => {
  apps.forEach((app) => app.unmount())
  vi.unstubAllGlobals()
})

describe('삭제와 목록', () => {
  it('40개 중 하나를 지우고 더 보면 39개가 중복·누락 없이 최근 순으로 보인다', async () => {
    await open(40)
    await remove(35)
    await flush()
    expect(shownIds()).toEqual(range(40, 20).filter((x) => x !== 35)) // 빈자리를 다음 대화로 채웠다
    await vm.loadSessions(true)
    expect(shownIds()).toEqual(ids)
    expect([vm.sessions.length, vm.sessionsTotal, hasMore()]).toEqual([39, 39, false])
  })

  it.each([[21, 20], [20, 19], [1, 0]])('%i개에서 하나를 지우면 %i개가 모두 보이고 더 보기가 없다', async (before, after) => {
    await open(before)
    await remove(before)
    await flush()
    expect(shownIds()).toEqual(ids)
    expect([vm.sessions.length, vm.sessionsTotal, hasMore()]).toEqual([after, after, false])
  })

  it('이어서 여러 개를 지워도 개수와 순서가 맞는다', async () => {
    await open(45)
    for (const id of [45, 44, 30, 26, 27]) {
      await remove(id)
      await flush()
    }
    await vm.loadSessions(true)
    await vm.loadSessions(true)
    expect(shownIds()).toEqual(ids)
    expect(vm.sessionsTotal).toBe(40)
  })

  it('더 보기 응답을 기다리는 동안에는 지우지 않는다 → 삭제 전 응답이 삭제 뒤에 올 수 없다', async () => {
    await open(40)
    hold.add('list')
    vm.loadSessions(true)
    await remove(40)
    expect(window.confirm).not.toHaveBeenCalled()
    expect(api.deleteChatSession).not.toHaveBeenCalled()
    await release('list')
    expect([vm.sessions.length, vm.sessionsTotal]).toEqual([40, 40])
    await remove(40) // 응답이 온 뒤에는 지울 수 있다
    expect(vm.sessionsTotal).toBe(39)
  })

  it('지우는 동안에는 더 보기를 하지 않고, 버튼을 여러 번 눌러도 삭제 요청은 한 번이다', async () => {
    await open(40)
    hold.add('delete')
    remove(40)
    remove(40)
    remove(39)
    vm.loadSessions(true)
    expect(api.fetchChatSessions).toHaveBeenCalledTimes(1) // 처음 연 목록뿐
    expect(api.deleteChatSession).toHaveBeenCalledTimes(1)
    await release('delete')
    await vm.loadSessions(true)
    expect(shownIds()).toEqual(ids)
  })

  it('더 보기를 두 번 눌러도 요청은 한 번이다', async () => {
    await open(40)
    hold.add('list')
    vm.loadSessions(true)
    vm.loadSessions(true)
    expect(held.list).toHaveLength(1)
  })

  it('목록을 받는 사이 새 대화가 생기면 낡은 응답을 버리고 다시 받는다', async () => {
    hold.add('list')
    await open(3)
    await ask('새 질문') // 4번 대화가 생긴다. 붙잡아 둔 목록에는 없다
    await release('list')
    await release('list')
    expect(shownIds()).toEqual([4, 3, 2, 1])
    expect(vm.sessionsTotal).toBe(4)
  })

  it('다른 탭에서 이미 지운 대화(404)면 목록을 서버에 맞춘다', async () => {
    await open(40)
    ids = ids.filter((x) => x !== 38)
    await remove(38)
    await flush()
    await vm.loadSessions(true)
    expect(shownIds()).toEqual(ids)
    expect([vm.sessionsTotal, vm.sessionsError]).toEqual([39, ''])
  })

  it.each([403, 500, 0])('삭제가 실패하면(%i) 목록·대화가 그대로이고 다시 쓸 수 있다', async (status) => {
    await open(25)
    await vm.openSession(25)
    saveChatPhoto(25, 0, 'p')
    api.deleteChatSession.mockRejectedValueOnce(apiError(status))
    await remove(25)
    expect(vm.sessionsError).toBe('대화를 삭제하지 못했습니다.')
    expect([vm.sessions.length, vm.sessionsTotal, vm.sessionId, vm.deletingId]).toEqual([20, 25, 25, null])
    expect(contents()).toEqual(['25번 질문'])
    expect(loadChatPhoto(25, 0)).toBe('p')
    vm.question = '이어서'
    expect(vm.canSend).toBe(true)
  })

  it('확인창에서 취소하면 삭제 요청을 보내지 않는다', async () => {
    await open(3)
    window.confirm.mockReturnValue(false)
    await remove(3)
    expect(api.deleteChatSession).not.toHaveBeenCalled()
    expect(shownIds()).toEqual([3, 2, 1])
  })
})

describe('삭제·대화 열기·보내기가 겹칠 때', () => {
  it('다른 대화를 여는 동안에는 보내지 않는다 → 보던 대화에 잘못 붙지 않는다', async () => {
    await open(3)
    await vm.openSession(3)
    hold.add('open')
    vm.openSession(1)
    await ask('이 질문은 1번에')
    expect(api.sendChatMessage).not.toHaveBeenCalled()
    await release('open')
    expect(vm.question).toBe('이 질문은 1번에') // 적던 글은 남는다
    await ask(vm.question)
    expect(api.sendChatMessage.mock.calls[0][0].session_id).toBe(1)
  })

  it('지우는 동안에는 대화를 열거나 Enter로 보내지 않는다', async () => {
    await open(3)
    await vm.openSession(3)
    hold.add('delete')
    remove(2)
    vm.openSession(1)
    await ask('질문')
    expect(api.fetchChatSession).toHaveBeenCalledTimes(1)
    expect(api.sendChatMessage).not.toHaveBeenCalled()
    await release('delete')
    expect([vm.sessionId, vm.question, vm.canSend]).toEqual([3, '질문', true]) // 다른 대화를 지우면 보던 대화·적던 글은 그대로
    expect(contents()).toEqual(['3번 질문'])
  })

  it('여는 중인 대화를 지우면 늦게 온 응답을 보여 주지 않는다', async () => {
    await open(3)
    hold.add('open')
    vm.openSession(3)
    await remove(3)
    await release('open')
    expect([vm.sessionId, vm.openingId, vm.messages.length]).toEqual([null, null, 0])
  })

  it('여는 중인 대화의 응답이 삭제보다 먼저 와도 삭제가 끝나면 비운다', async () => {
    await open(3)
    hold.add('open').add('delete')
    vm.openSession(3)
    remove(3)
    await release('open')
    await release('delete')
    expect([vm.sessionId, vm.messages.length]).toEqual([null, 0])
  })

  it('여는 중에 새 대화를 누르면 늦게 온 응답이 덮어쓰지 않고, 질문은 새 대화로 간다', async () => {
    await open(3)
    hold.add('open')
    vm.openSession(3)
    vm.newChat()
    await release('open')
    expect([vm.sessionId, vm.messages.length]).toEqual([null, 0])
    await ask('새 질문')
    expect(api.sendChatMessage.mock.calls[0][0]).toEqual({ message: '새 질문' })
  })

  it('보던 대화를 지우면 빈 새 대화가 되고, 다음 질문에 지운 대화 id를 넣지 않는다', async () => {
    await open(3)
    await vm.openSession(3)
    await remove(3)
    expect([vm.sessionId, vm.messages.length]).toEqual([null, 0])
    await ask('새 질문')
    expect(api.sendChatMessage.mock.calls[0][0]).toEqual({ message: '새 질문' })
  })

  it('답변을 받는 동안에는 지우지 않는다', async () => {
    await open(3)
    hold.add('send')
    await ask('질문')
    await remove(2)
    expect(api.deleteChatSession).not.toHaveBeenCalled()
    await release('send')
    expect(vm.sending).toBe(false)
  })

  it('여러 대화를 빠르게 누르면 응답 순서와 상관없이 마지막에 누른 대화만 보인다', async () => {
    await open(3)
    hold.add('open')
    vm.openSession(3)
    vm.openSession(2)
    vm.openSession(1)
    await release('open', 2)
    await release('open', 0)
    await release('open', 0)
    expect([vm.sessionId, contents()]).toEqual([1, ['1번 질문']])
    vm.openSession(3)
    vm.openSession(1) // 보던 대화를 다시 누르면 여는 중이던 3번을 취소한다
    await release('open')
    expect([vm.sessionId, vm.openingId]).toEqual([1, null])
  })

  it('대화를 여는 데 실패하면 보던 대화로 계속 쓸 수 있다', async () => {
    await open(3)
    await vm.openSession(3)
    api.fetchChatSession.mockRejectedValueOnce(apiError(500))
    await vm.openSession(1)
    vm.question = '이어서'
    expect([vm.sessionsError, vm.sessionId, vm.openingId, vm.canSend]).toEqual(['대화를 불러오지 못했습니다.', 3, null, true])
  })
})

describe('사진 사본이 늦게 만들어질 때', () => {
  const STORE = 'farmit.chatPhotos'
  const stored = () => JSON.parse(localStorage.getItem(STORE) ?? '[]')

  async function sendPhoto(text = '사진 질문') {
    hold.add('thumb')
    vm.photo = 'big'
    await ask(text)
    return vm.sessionId
  }

  it('지우거나 로그아웃하지 않으면 저장하고, 대화를 다시 열면 보인다', async () => {
    await open(3)
    const id = await sendPhoto()
    expect(loadChatPhoto(id, 0)).toBe('') // 아직 줄이는 중
    await release('thumb')
    expect(stored()).toEqual([[`${id}:0`, 'small:big']])
    vm.newChat()
    api.fetchChatSession.mockResolvedValueOnce({ ...row(id), messages: [{ role: 'user', content: `${PHOTO_PREFIX}사진 질문` }] })
    await vm.openSession(id)
    expect(vm.messages[0].image).toBe('small:big')
  })

  it('지운 대화의 사진은 다시 저장하지 않고, 다른 대화의 사진은 저장한다', async () => {
    await open(3)
    const gone = await sendPhoto()
    vm.newChat()
    const kept = await sendPhoto()
    await remove(gone)
    await release('thumb')
    await release('thumb')
    expect(stored()).toEqual([[`${kept}:0`, 'small:big']])
  })

  it('다른 탭에서 지운 대화의 사진은 저장하지 않고, 다른 대화의 사진은 저장한다', async () => {
    await open(3)
    const gone = await sendPhoto()
    vm.newChat()
    const kept = await sendPhoto()
    const other = await openTab()
    await other.vm.removeSession(row(gone))
    await release('thumb')
    await release('thumb')
    expect(stored()).toEqual([[`${kept}:0`, 'small:big']])
  })

  it('이어 묻는 질문을 보낸 직후(서버 응답 전) 다른 탭에서 대화를 지워도 저장하지 않는다', async () => {
    await open(3)
    await vm.openSession(3)
    const other = await openTab()
    api.sendChatMessage.mockImplementationOnce(async (body, { onEvent }) => {
      await other.vm.removeSession(row(3))
      onEvent('session', { session_id: 3, remaining_today: 19 })
    })
    await sendPhoto()
    await release('thumb')
    expect(stored()).toEqual([])
  })

  it.each([
    ['로그아웃', (a) => a.logout()],
    ['탈퇴', (a) => a.withdraw('pw')],
  ])('%s한 뒤에는 저장하지 않는다', async (_, leave) => {
    await open(3)
    await sendPhoto()
    await leave(auth)
    await release('thumb')
    expect(localStorage.getItem(STORE)).toBeNull()
  })

  it.each([
    ['로그아웃', (a) => a.logout()],
    ['탈퇴', (a) => a.withdraw('pw')],
  ])('다른 탭에서 %s한 뒤에는 저장하지 않는다', async (_, leave) => {
    await open(3)
    await sendPhoto()
    const other = await openTab()
    await leave(other.auth)
    expect(auth.user).not.toBeNull() // 이 탭은 아직 모른다
    await release('thumb')
    expect(localStorage.getItem(STORE)).toBeNull()
  })

  it('새 대화의 id를 받기 전에 다른 탭에서 로그아웃해도 저장하지 않는다', async () => {
    await open(3)
    const other = await openTab()
    api.sendChatMessage.mockImplementationOnce(async (body, { onEvent }) => {
      await other.auth.logout()
      onEvent('session', { session_id: 4, remaining_today: 19 })
    })
    await sendPhoto()
    await release('thumb')
    expect(localStorage.getItem(STORE)).toBeNull()
  })

  it('질문이 저장되지 않았거나 사진을 줄이지 못하면 빈 자리를 남기지 않는다', async () => {
    await open(3)
    api.sendChatMessage.mockRejectedValueOnce(apiError(400))
    await sendPhoto()
    expect(stored()).toEqual([])
    await sendPhoto()
    held.thumb[0].fail(new Error('x'))
    await flush()
    expect(stored()).toEqual([])
  })

  // ── 저장된 사진 30장이 있을 때 (자리는 30장에 세지 않는다) ──
  const photos = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => [`${from + i}:0`, `p${from + i}`])
  const fill30 = () => photos(101, 130).forEach(([k, d]) => saveChatPhoto(k.split(':')[0], 0, d))
  const abort = Object.assign(new Error('취소'), { name: 'AbortError' })

  it.each([
    ['400', apiError(400)], ['404', apiError(404)], ['429', apiError(429)], ['네트워크 오류', apiError(0)], ['취소', abort],
  ])('질문이 저장되지 않으면(%s) 있던 30장이 그대로다', async (_, failure) => {
    await open(3)
    fill30()
    api.sendChatMessage.mockRejectedValueOnce(failure)
    await sendPhoto()
    expect(stored()).toEqual(photos(101, 130))
  })

  it('사진을 줄이지 못해도 있던 30장이 그대로다', async () => {
    await open(3)
    fill30()
    await sendPhoto()
    held.thumb[0].fail(new Error('x'))
    await flush()
    expect(stored()).toEqual(photos(101, 130))
  })

  it('여러 장을 줄이는 동안에는 있던 30장이 그대로고, 저장할 때마다 가장 오래된 것만 빠진다', async () => {
    await open(3)
    fill30()
    const sent = []
    for (let i = 0; i < 3; i++) {
      sent.push(await sendPhoto())
      vm.newChat()
    }
    expect(stored().filter(([, d]) => d)).toEqual(photos(101, 130))
    await release('thumb')
    expect(stored().filter(([, d]) => d)).toEqual([...photos(102, 130), [`${sent[0]}:0`, 'small:big']])
    await release('thumb')
    await release('thumb')
    expect(stored()).toEqual([...photos(104, 130), ...sent.map((id) => [`${id}:0`, 'small:big'])])
  })

  it('보내다 만 자리는 쌓이지 않고, 사진을 밀어내지도 않는다', async () => {
    const { holdChatPhoto } = await import('@/utils/chat')
    fill30()
    for (let i = 0; i < 100; i++) holdChatPhoto(null, 0)
    expect(stored().filter(([, d]) => !d)).toHaveLength(30)
    expect(stored().filter(([, d]) => d)).toEqual(photos(101, 130))
  })

  /** 저장소에 limit 글자까지만 들어간다 */
  function limitStorage(limit) {
    const store = new Map([[STORE, localStorage.getItem(STORE)]])
    vi.stubGlobal('localStorage', {
      getItem: (k) => store.get(k) ?? null,
      setItem: (k, v) => {
        if (v.length > limit) throw new Error('QuotaExceededError')
        store.set(k, v)
      },
      removeItem: (k) => store.delete(k),
    })
  }

  it.each([['쓰기가 막히면', 0], ['자리를 만들 공간도 없으면', 5]])('%s 질문은 보내고 있던 사진은 그대로 둔다', async (_, spare) => {
    await open(3)
    fill30()
    limitStorage(spare && localStorage.getItem(STORE).length + spare)
    await sendPhoto()
    await release('thumb')
    expect([vm.sessionId, vm.messages[1].state]).toEqual([4, 'done'])
    expect(stored()).toEqual(photos(101, 130))
  })

  it('사진을 넣을 공간만 모자라면 저장할 때 오래된 사진부터 필요한 만큼만 버린다', async () => {
    await open(3)
    photos(101, 103).forEach(([k, d]) => saveChatPhoto(k.split(':')[0], 0, d.repeat(50)))
    limitStorage(localStorage.getItem(STORE).length + 60)
    thumbnailDataUrl.mockResolvedValueOnce('n'.repeat(200))
    await sendPhoto()
    expect(stored().map(([k]) => k)).toEqual(['102:0', '103:0', '4:0'])
  })

  // ── 두 탭이 같은 대화에 같은 질문 순서로 사진을 보낼 때 ──
  describe('두 탭이 같은 대화에 함께 보내면', () => {
    let A, B
    /** 사진 질문을 보낸다. 반환: 전송을 실패시키는 함수 (fails일 때) */
    async function sendIn(tab, photo, fails) {
      let fail
      if (fails) api.sendChatMessage.mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
      tab.vm.photo = photo
      tab.vm.onKeydown({ key: 'Enter', shiftKey: false, isComposing: false, preventDefault() {} })
      await flush()
      return async () => {
        fail(apiError(400))
        await flush()
      }
    }
    beforeEach(async () => {
      await open(3)
      A = { vm, auth }
      B = await openTab()
      await A.vm.openSession(3)
      await B.vm.openSession(3)
      saveChatPhoto(3, 0, 'old') // 앞 질문의 사진
      saveChatPhoto(2, 0, 'other') // 다른 대화의 사진
      hold.add('thumb')
    })
    const OLD = [['3:0', 'old'], ['2:0', 'other']]

    it('자리는 요청마다 따로 있다', async () => {
      await sendIn(A, 'A')
      await sendIn(B, 'B')
      const names = stored().filter(([, d]) => !d).map(([k]) => k)
      expect(names.map((k) => k.split('#')[0])).toEqual(['3:1', '3:1'])
      expect(new Set(names).size).toBe(2)
    })

    it.each([['A', 'B'], ['B', 'A']])('%s가 저장되고 %s의 전송이 실패하면 저장된 쪽 사진만 남는다', async (ok) => {
      const [good, bad] = ok === 'A' ? [A, B] : [B, A]
      let failBad
      if (ok === 'A') {
        await sendIn(good, ok)
        failBad = await sendIn(bad, 'x', true)
      } else {
        failBad = await sendIn(bad, 'x', true)
        await sendIn(good, ok)
      }
      await failBad()
      await release('thumb')
      expect(stored()).toEqual([...OLD, ['3:1', `small:${ok}`]])
    })

    it('A의 사진을 줄이지 못해도 B의 사진은 저장한다', async () => {
      await sendIn(A, 'A')
      await sendIn(B, 'B')
      held.thumb.shift().fail(new Error('x'))
      await flush()
      await release('thumb')
      expect(stored()).toEqual([...OLD, ['3:1', 'small:B']])
    })

    it('둘 다 실패하면 자리 없이 있던 사진만 남는다', async () => {
      const failA = await sendIn(A, 'A', true)
      const failB = await sendIn(B, 'B', true)
      await failA()
      await failB()
      expect(stored()).toEqual(OLD)
    })

    it('이미 저장된 사진과 같은 순서로 보낸 질문이 실패해도 그 사진은 남는다', async () => {
      await sendIn(A, 'A')
      await release('thumb')
      const failB = await sendIn(B, 'B', true)
      await failB()
      expect(stored()).toEqual([...OLD, ['3:1', 'small:A']])
    })

    it('대화를 지우면 둘 다 저장하지 않고, 다른 대화의 사진은 남는다', async () => {
      await sendIn(A, 'A')
      await sendIn(B, 'B')
      const C = await openTab()
      await C.vm.removeSession(row(3))
      await release('thumb')
      await release('thumb')
      expect(stored()).toEqual([['2:0', 'other']])
    })

    it.each([['로그아웃', (a) => a.logout()], ['탈퇴', (a) => a.withdraw('pw')]])('%s하면 둘 다 저장하지 않는다', async (_, leave) => {
      await sendIn(A, 'A')
      await sendIn(B, 'B')
      await leave((await openTab()).auth)
      await release('thumb')
      await release('thumb')
      expect(localStorage.getItem(STORE)).toBeNull()
    })
  })

  it('저장소를 쓸 수 없어도 질문은 그대로 보낸다', async () => {
    const blocked = () => { throw new Error('blocked') }
    vi.stubGlobal('localStorage', { getItem: blocked, setItem: blocked, removeItem: blocked })
    await open(3)
    await sendPhoto()
    await release('thumb')
    expect([vm.sessionId, vm.messages[0].image, vm.messages[1].state]).toEqual([4, 'big', 'done'])
  })
})

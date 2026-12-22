import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import http from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'
import LoginView from '@/views/LoginView.vue'
import OpsMembersView from '@/views/OpsMembersView.vue'
import { fire, mount } from './helpers/render'

vi.mock('@/api/http', () => ({ default: { get: vi.fn(), patch: vi.fn(), post: vi.fn() } }))
const confirm = vi.fn()
vi.stubGlobal('window', { confirm })
// 입력칸을 다시 그릴 때 Vue가 포커스 확인에 쓰는 이름. 값은 필요 없다
vi.stubGlobal('Document', class {})
vi.stubGlobal('ShadowRoot', class {})

const flush = async () => {
  for (let i = 0; i < 3; i++) await new Promise((resolve) => setTimeout(resolve))
}
const apiError = (status, code, message = '') =>
  Object.assign(new Error(String(status)), { response: { status }, apiError: { status, code, message, details: {} } })
const admin = { username: 'admin1', is_staff: true }
const member = (id, username, extra) => ({ id, username, email: 'fa***@example.com', sido: '충남', sigungu: '천안시',
  date_joined: '2026-12-01T09:00:00+09:00', last_login: '2026-12-22T08:10:00+09:00', is_active: true, is_admin: false, ...extra })

function setup(Component) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const Empty = { render: () => null }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['ops', 'ops-members', 'dashboard', 'login', 'signup', 'find-username', 'password-reset']
      .map((name) => ({ path: `/${name}`, name, component: Empty }))
      .concat({ path: '/error/:kind', name: 'error', component: Empty }),
  })
  return { router, draw: () => mount(Component, {}, (a) => a.use(pinia).use(router)) }
}
const button = (root, label) => root.all((n) => n.tag === 'button' && n.textContent.trim() === label)[0]
const type = (input, value) => input.props['onUpdate:modelValue'](value)

beforeEach(() => {
  for (const f of [http.get, http.patch, http.post, confirm]) f.mockReset()
})

describe('회원 관리 화면 (REQ-OPS-003·004)', () => {
  // 서버 흉내: 상태를 바꾸면 다음 목록에 반영된다
  async function open(list, { total } = {}) {
    http.get.mockImplementation(async (url, { params } = {}) => {
      if (url === '/users/me') return { data: { data: { ...admin, is_staff: false } } }
      const found = list.filter((m) => params.status === 'all' || m.is_active === (params.status === 'active'))
      return { data: { data: found.map((m) => ({ ...m })), meta: { page: params.page, size: 20, total: total ?? found.length, new_days: 7,
        summary: { total: 41, new: 5, suspended: list.filter((m) => !m.is_active).length } } } }
    })
    http.patch.mockImplementation(async (url, body) => {
      list.find((m) => url === `/ops/members/${m.id}`).is_active = body.is_active
    })
    const { router, draw } = setup(OpsMembersView)
    await router.push('/ops-members')
    useAuthStore().setUser(admin)
    const { app, root } = draw()
    await flush()
    const press = async (label) => {
      fire(button(root, label), 'click')
      await flush()
    }
    const lastParams = () => http.get.mock.calls.filter(([url]) => url === '/ops/members').at(-1)[1].params
    const search = async (text) => {
      type(root.all((n) => n.tag === 'input')[0], text)
      fire(root.all((n) => n.tag === 'form')[0], 'submit')
      await flush()
    }
    const listCalls = () => http.get.mock.calls.filter(([url]) => url === '/ops/members').length
    const usable = () => root.all((n) => n.tag === 'button' && n.props['aria-label']).filter((n) => !n.props.disabled).length
    const pressed = () => root.all((n) => n.props['aria-pressed'] === true).map((n) => n.textContent.trim())
    const spinning = () => root.all((n) => n.props['aria-busy'] === true).length
    return { app, root, router, auth: useAuthStore(), press, search, lastParams, listCalls, usable, pressed, spinning }
  }

  it('요약과 회원을 보여 주고, 관리자에게는 정지 버튼이 없다', async () => {
    const { root } = await open([
      member(1, 'farmer01'),
      member(2, 'root01', { is_admin: true, sido: null, sigungu: null, email: '', last_login: null }),
    ])
    for (const text of ['전체 회원41명', '최근 7일 가입5명', '이용 정지0명', 'farmer01', '충남 천안시', 'fa***@example.com',
      '가입 2026-12-01', '마지막 로그인 2026-12-22 08:10', '관리자', '지역 없음', '이메일 없음', '마지막 로그인 없음'])
      expect(root.textContent).toContain(text)
    expect(root.all((n) => n.tag === 'button' && n.props['aria-label']).map((n) => n.props['aria-label'])).toEqual(['farmer01 이용 정지'])
    expect(root.all((n) => n.props['aria-current'] === 'page').map((n) => n.textContent.trim())).toEqual(['회원 관리'])
    expect(root.all((n) => n.props['aria-pressed'] === true).map((n) => n.textContent.trim())).toEqual(['전체'])
  })

  it('확인 창에서 취소하면 정지하지 않는다', async () => {
    const t = await open([member(1, 'farmer01')])
    confirm.mockReturnValue(false)
    await t.press('이용 정지')
    expect(confirm.mock.calls[0][0]).toContain('farmer01')
    expect(http.patch).not.toHaveBeenCalled()
  })

  it('정지하면 목록과 요약이 바뀌고, 다시 풀 수 있다', async () => {
    const t = await open([member(1, 'farmer01')])
    confirm.mockReturnValue(true)
    await t.press('이용 정지')
    expect(http.patch).toHaveBeenLastCalledWith('/ops/members/1', { is_active: false })
    expect(t.root.textContent).toContain('이용 정지1명')
    expect(useToastStore().items.at(-1).message).toContain('정지했습니다')
    await t.press('정지 해제')
    expect(http.patch).toHaveBeenLastCalledWith('/ops/members/1', { is_active: true })
    expect(t.root.textContent).toContain('이용 정지0명')
  })

  it('찾기·상태를 바꾸면 첫 쪽부터 다시 받는다', async () => {
    const t = await open([member(1, 'farmer01')], { total: 45 })
    expect(t.root.textContent).toContain('1 / 3')
    await t.press('다음')
    expect(t.lastParams()).toEqual({ q: '', status: 'all', page: 2, size: 20 })
    await t.search(' farm ')
    expect(t.lastParams()).toEqual({ q: 'farm', status: 'all', page: 1, size: 20 })
    await t.press('다음')
    await t.press('정지')
    expect(t.lastParams()).toEqual({ q: 'farm', status: 'suspended', page: 1, size: 20 })
    expect(t.root.textContent).toContain('조건에 맞는 회원이 없습니다')
  })

  it('마지막 쪽이 없어지면 있는 쪽으로 돌아간다', async () => {
    const list = Array.from({ length: 21 }, (_, i) => member(i + 1, `user${i + 1}`))
    const t = await open(list)
    await t.press('다음')
    list.pop()
    await t.press('새로고침')
    expect(t.lastParams().page).toBe(1)
    expect(t.root.textContent).toContain('20명')
  })

  it('정지가 거절되면(그 사이 관리자가 됨) 이유를 알리고 목록을 다시 받는다', async () => {
    const list = [member(1, 'farmer01')]
    const t = await open(list)
    confirm.mockReturnValue(true)
    http.patch.mockImplementation(async () => {
      list[0].is_admin = true
      throw apiError(409, 'ADMIN_MEMBER', '관리자 계정은 정지하거나 해제할 수 없습니다.')
    })
    await t.press('이용 정지')
    expect(useToastStore().items.at(-1).message).toContain('관리자 계정')
    expect(t.root.textContent).toContain('farmer01 관리자')
  })

  it.each(['목록 조회', '정지'])('관리자에서 해제된 뒤 %s가 403이면 회원 정보를 지우고 안내 화면으로 간다', async (what) => {
    const t = await open([member(1, 'farmer01')])
    confirm.mockReturnValue(true)
    const ok = http.get.getMockImplementation()
    if (what === '정지') http.patch.mockRejectedValue(apiError(403, 'FORBIDDEN'))
    else http.get.mockImplementation(async (url, o) => {
      if (url === '/ops/members') throw apiError(403, 'FORBIDDEN')
      return ok(url, o)
    })
    await t.press(what === '정지' ? '이용 정지' : '새로고침')
    expect(t.root.textContent).not.toContain('farmer01')
    expect(t.router.currentRoute.value.params.kind).toBe('staff-only')
    expect(useAuthStore().user.is_staff).toBe(false)
  })

  it('네트워크 오류면 앞서 받은 목록을 남기고 안내한다', async () => {
    const t = await open([member(1, 'farmer01')])
    http.get.mockRejectedValue(apiError(0, null))
    await t.press('새로고침')
    expect(t.root.textContent).toContain('회원 목록을 불러오지 못했습니다.')
    expect(t.root.textContent).toContain('farmer01')
    expect([t.usable(), t.spinning()]).toEqual([1, 0])
  })

  // ── 조건과 목록이 어긋나지 않는다 ──
  const page = (names, params = {}, total = names.length) => ({ data: { data: names.map((n, i) => member(i + 1, n)),
    meta: { page: 1, size: 20, total, new_days: 7, summary: { total: 41, new: 5, suspended: 0 }, ...params } } })
  // 다음 요청 하나를 붙잡아 두었다가 원하는 때에 끝낸다
  function hold(method) {
    const held = {}
    method.mockImplementationOnce(() => new Promise((ok, fail) => Object.assign(held, { ok, fail })))
    return held
  }
  const FAIL = '회원 목록을 불러오지 못했습니다.'

  it.each([
    ['전체에서 정지로', null, (t) => t.press('정지'), '전체'],
    ['이용 중에서 정지로', '이용 중', (t) => t.press('정지'), '이용 중'],
    ['검색', null, (t) => t.search('zzz'), '전체'],
    ['2쪽으로', null, (t) => t.press('다음'), '전체'],
  ])('조건을 바꾸다 실패하면 보이는 목록의 조건이 그대로 남고, 다시 하면 된다: %s', async (_, first, change, filter) => {
    const t = await open([member(1, 'farmer01')], { total: 45 })
    if (first) await t.press(first)
    const before = t.lastParams()
    http.get.mockRejectedValueOnce(apiError(0, null))
    await change(t)
    const tried = t.lastParams()
    expect(tried).not.toEqual(before)
    for (const text of [FAIL, 'farmer01', '1 / 3']) expect(t.root.textContent).toContain(text)
    expect(t.root.textContent).not.toContain('검색 결과')
    expect([t.pressed(), t.spinning()]).toEqual([[filter], 0])
    await t.press('새로고침') // 보이는 조건으로 다시 받는다
    expect(t.lastParams()).toEqual(before)
    await change(t)
    expect(t.lastParams()).toEqual(tried)
    expect(t.root.textContent).not.toContain(FAIL)
  })

  it('조건을 바꿔 불러오는 동안에는 이전 목록의 회원을 정지할 수 없다', async () => {
    const t = await open([member(1, 'farmer01')])
    const held = hold(http.get)
    await t.press('정지')
    expect([t.usable(), t.pressed()]).toEqual([0, ['전체']])
    held.ok(page(['banned01']))
    await flush()
    expect([t.usable(), t.pressed()]).toEqual([1, ['정지']])
  })

  it.each(['ok', 'fail'])('이전 요청이 나중에 끝나도(%s) 최신 목록을 덮지 않고, 먼저 고른 조건도 잃지 않는다', async (how) => {
    const t = await open([member(1, 'farmer01')])
    const [old, latest] = [hold(http.get), hold(http.get)]
    await t.press('이용 중')
    await t.search('new')
    expect(t.lastParams()).toEqual({ q: 'new', status: 'active', page: 1, size: 20 })
    latest.ok(page(['new01']))
    await flush()
    if (how === 'ok') old.ok(page(['old01']))
    else old.fail(apiError(500, 'INTERNAL_ERROR'))
    await flush()
    for (const text of ['new01', "'new' 검색 결과 1명"]) expect(t.root.textContent).toContain(text)
    for (const text of ['old01', FAIL]) expect(t.root.textContent).not.toContain(text)
    expect([t.pressed(), t.spinning()]).toEqual([['이용 중'], 0])
  })

  it('쪽이 없어지면 한 번만 더 요청하고, 회원이 0명이어도 끝난다', async () => {
    const list = Array.from({ length: 21 }, (_, i) => member(i + 1, `user${i + 1}`))
    const t = await open(list)
    await t.press('다음')
    list.length = 0
    const before = t.listCalls()
    await t.press('새로고침')
    expect(t.listCalls() - before).toBe(2)
    expect(t.root.textContent).toContain('조건에 맞는 회원이 없습니다')
    expect(t.spinning()).toBe(0)
  })

  // ── 정지 요청을 기다리는 동안 ──
  it.each([
    ['화면 이탈, 성공', (t) => t.app.unmount(), 'ok'],
    ['화면 이탈, 실패', (t) => t.app.unmount(), 'fail'],
    ['로그아웃', (t) => t.auth.logout(), 'ok'],
    ['로그아웃, 실패', (t) => t.auth.logout(), 'fail'],
    ['다른 관리자 로그인', (t) => t.auth.login('admin2', 'pw'), 'ok'],
    ['다른 관리자 로그인, 실패', (t) => t.auth.login('admin2', 'pw'), 'fail'],
  ])('떠난 뒤에 끝난 정지 요청은 토스트·재조회·이동·권한 변경을 하지 않는다: %s', async (_, leave, how) => {
    const t = await open([member(1, 'farmer01')])
    confirm.mockReturnValue(true)
    http.post.mockResolvedValue({ data: { data: { username: 'admin2', is_staff: true } } })
    const held = hold(http.patch)
    await t.press('이용 정지')
    await leave(t)
    const [user, calls] = [t.auth.user, http.get.mock.calls.length]
    const replace = vi.spyOn(t.router, 'replace')
    if (how === 'ok') held.ok()
    else held.fail(apiError(403, 'FORBIDDEN'))
    await flush()
    expect(useToastStore().items).toEqual([])
    expect(http.get.mock.calls).toHaveLength(calls)
    expect(t.auth.user).toEqual(user)
    expect(replace).not.toHaveBeenCalled()
  })

  it.each([
    ['로그아웃', null],
    ['다른 관리자 로그인', { username: 'admin2', is_staff: true }],
    ['같은 아이디로 다시 로그인', admin],
  ])('늦게 온 이전 로그인의 목록 403이 지금 계정을 바꾸지 않는다: %s', async (_, now) => {
    const t = await open([member(1, 'farmer01')])
    http.post.mockResolvedValue({ data: { data: now } })
    const held = hold(http.get)
    await t.press('새로고침')
    await t.auth.logout()
    if (now) await t.auth.login(now.username, 'pw')
    held.fail(apiError(403, 'FORBIDDEN'))
    await flush()
    expect(t.auth.user).toEqual(now)
    expect(t.router.currentRoute.value.name).toBe('ops-members')
    expect(http.get).not.toHaveBeenCalledWith('/users/me', expect.anything())
  })

  it.each([
    ['검색', (t) => t.search('farm'), { q: 'farm', page: 1 }],
    ['쪽 이동', (t) => t.press('다음'), { q: '', page: 2 }],
  ])('기다리는 동안 조건을 바꾸면 끝난 뒤 새 조건으로 다시 받는다: %s', async (_, change, expected) => {
    const t = await open([member(1, 'farmer01')], { total: 45 })
    confirm.mockReturnValue(true)
    const held = hold(http.patch)
    await t.press('이용 정지')
    await change(t)
    const before = t.listCalls()
    held.ok()
    await flush()
    expect(t.listCalls() - before).toBe(1)
    expect(t.lastParams()).toMatchObject(expected)
    expect([t.usable(), t.spinning()]).toEqual([1, 0])
  })

  it.each([
    ['네트워크 오류', apiError(0, null), 0],
    ['CSRF 실패', apiError(403, 'CSRF_FAILED', '다시 시도해 주세요.'), 1],
    ['탈퇴한 회원', apiError(404, 'NOT_FOUND', '없는 회원입니다.'), 1],
  ])('정지가 실패하면 버튼이 다시 눌리고 화면에 남는다: %s', async (_, error, toasts) => {
    const t = await open([member(1, 'farmer01')])
    confirm.mockReturnValue(true)
    http.patch.mockRejectedValueOnce(error)
    await t.press('이용 정지')
    expect([t.usable(), t.spinning()]).toEqual([1, 0])
    expect(useToastStore().items).toHaveLength(toasts)
    expect(t.router.currentRoute.value.name).toBe('ops-members')
    expect(t.auth.user.is_staff).toBe(true)
  })

  // ── 권한이 거절된 뒤에 온, 권한이 있을 때 보낸 조회 ──
  const me = (user) => ({ data: { data: user } })
  // 정지와 새로고침을 함께 보낸 상태에서 정지가 거절된다. 그 뒤 /users/me도 붙잡아 둔다
  async function denied(error = apiError(403, 'FORBIDDEN')) {
    const t = await open([member(1, 'farmer01')])
    confirm.mockReturnValue(true)
    const [patch, list, check] = [hold(http.patch), hold(http.get), hold(http.get)]
    await t.press('이용 정지')
    await t.press('새로고침')
    patch.fail(error)
    await flush()
    expect(t.root.textContent).not.toContain('farmer01') // 확인을 기다리는 동안에도 보이지 않는다
    return { ...t, list, check }
  }
  const lateList = async (t) => {
    t.list.ok(page(['farmer01']))
    await flush()
    for (const text of ['farmer01', '전체 회원']) expect(t.root.textContent).not.toContain(text)
  }

  it.each([
    ['관리자가 아님', (t) => t.check.ok(me({ ...admin, is_staff: false }))],
    ['네트워크 실패', (t) => t.check.fail(new Error('Network Error'))],
  ])('정지가 403이면 늦게 성공한 조회가 회원 정보를 다시 보이지 않고 안내 화면으로 간다: %s', async (_, finish) => {
    const t = await denied()
    await lateList(t)
    expect(t.router.currentRoute.value.name).toBe('ops-members') // 아직 권한을 확인하는 중
    finish(t)
    await flush()
    expect(t.root.textContent).not.toContain('farmer01')
    expect(t.router.currentRoute.value.params.kind).toBe('staff-only')
    expect([t.auth.user.is_staff, t.spinning()]).toEqual([false, 0])
  })

  it('조회가 안내 화면으로 간 뒤에 성공해도 다시 보이지 않는다', async () => {
    const t = await denied()
    t.check.ok(me({ ...admin, is_staff: false }))
    await flush()
    await lateList(t)
    expect(t.spinning()).toBe(0)
  })

  it('권한을 확인하는 동안 계정이 바뀌면 회원 정보도, 새 계정도 건드리지 않는다', async () => {
    const t = await denied()
    const next = { username: 'admin2', is_staff: true }
    http.post.mockResolvedValue({ data: { data: next } })
    await t.auth.logout()
    await t.auth.login('admin2', 'pw')
    await lateList(t)
    t.check.ok(me({ ...admin, is_staff: false }))
    await flush()
    expect(t.root.textContent).not.toContain('farmer01')
    expect(t.auth.user).toEqual(next)
    expect(t.router.currentRoute.value.name).toBe('ops-members')
  })

  it.each([
    ['검색', (t) => t.search('farm')],
    ['상태', (t) => t.press('정지')],
  ])('권한을 확인하는 동안 다시 조회해도(%s) 서버가 거절하면 보이지 않는다', async (_, again) => {
    const t = await denied()
    http.get.mockRejectedValueOnce(apiError(403, 'FORBIDDEN'))
    await again(t)
    await lateList(t)
    t.check.ok(me({ ...admin, is_staff: false }))
    await flush()
    expect(t.root.textContent).not.toContain('farmer01')
    expect(t.router.currentRoute.value.params.kind).toBe('staff-only')
    expect(t.spinning()).toBe(0)
  })

  it('확인해 보니 아직 관리자면 안내를 띄우고, 새로고침하면 다시 쓸 수 있다', async () => {
    const t = await denied()
    await lateList(t)
    const refresh = t.root.all((n) => n.props['aria-busy'] === true)
    expect(refresh.map((n) => n.props.disabled)).toEqual([true]) // 확인하는 동안 새로고침은 누를 수 없다
    t.check.ok(me(admin))
    await flush()
    expect(t.root.textContent).toContain(FAIL)
    expect(t.spinning()).toBe(0)
    await t.press('새로고침')
    expect(t.root.textContent).toContain('farmer01')
    expect(t.root.textContent).not.toContain(FAIL)
    expect(t.usable()).toBe(1) // 저장 중 표시가 남지 않았다
  })

  it('목록 조회 자신이 403인데 아직 관리자여도 불러오는 중 표시가 끝난다', async () => {
    const t = await open([member(1, 'farmer01')])
    http.get.mockRejectedValueOnce(apiError(403, 'FORBIDDEN')).mockResolvedValueOnce(me(admin))
    await t.press('새로고침')
    expect(t.root.textContent).not.toContain('farmer01')
    expect(t.root.textContent).toContain(FAIL)
    expect(t.spinning()).toBe(0)
  })

  it('정지가 401이어도 늦게 성공한 조회가 회원 정보를 다시 보이지 않는다', async () => {
    const t = await denied(apiError(401, 'NOT_AUTHENTICATED'))
    await lateList(t)
    expect(t.spinning()).toBe(0)
    expect(http.get).not.toHaveBeenCalledWith('/users/me', expect.anything())
  })

  it('없어진 쪽을 바로잡다 실패하면 앞서 본 쪽과 목록이 남고 더 요청하지 않는다', async () => {
    const t = await open(Array.from({ length: 21 }, (_, i) => member(i + 1, `user${i + 1}`)))
    await t.press('다음')
    const before = t.listCalls()
    http.get.mockResolvedValueOnce(page([], {}, 20)).mockRejectedValueOnce(apiError(0, null))
    await t.press('새로고침')
    expect(t.listCalls() - before).toBe(2)
    for (const text of ['2 / 2', 'user21', FAIL]) expect(t.root.textContent).toContain(text)
    expect(t.spinning()).toBe(0)
    await t.press('새로고침')
    expect(t.lastParams().page).toBe(2) // 보이는 조건으로 다시 받는다
  })

  // ── 조회 두 개가 겹친 사이의 권한 거절 ──
  // 목록이 보이는 상태에서 '이용 중'(old)과 '정지'(latest)를 잇달아 조회하고, 권한 확인(/users/me)까지 모두 붙잡아 둔다
  async function twoLists() {
    const t = await open([member(1, 'farmer01')])
    const server = http.get.getMockImplementation()
    const [lists, checks] = [[], []]
    http.get.mockImplementation((url) =>
      new Promise((ok, fail) => (url === '/users/me' ? checks : lists).push({ ok, fail })))
    const replace = vi.spyOn(t.router, 'replace')
    await t.press('이용 중')
    await t.press('정지')
    const [old, latest] = lists
    return { ...t, old, latest, lists, checks, replace, recover: () => http.get.mockImplementation(server) }
  }
  const FORBIDDEN = () => apiError(403, 'FORBIDDEN')
  const member1 = { ...admin, is_staff: false }
  const end = async (request, how, value) => {
    request[how](value)
    await flush()
  }
  const expectCleared = (t) => {
    for (const text of ['farmer01', '전체 회원']) expect(t.root.textContent).not.toContain(text)
  }
  const at = (t) => t.router.currentRoute.value.params.kind ?? t.router.currentRoute.value.name

  it('이전 조회 403 → 최신 조회 500: 403을 버리지 않고 회원 정보를 지우고 안내 화면으로 간다', async () => {
    const t = await twoLists()
    await end(t.old, 'fail', FORBIDDEN())
    expectCleared(t)
    await end(t.latest, 'fail', apiError(500, 'INTERNAL_ERROR'))
    expectCleared(t)
    expect([t.checks.length, at(t)]).toEqual([1, 'ops-members'])
    await end(t.checks[0], 'ok', me(member1))
    expect([at(t), t.auth.user.is_staff, t.spinning()]).toEqual(['staff-only', false, 0])
  })

  it('최신 조회 500 → 이전 조회 403: 오류로 남아 있던 회원 정보를 지운다', async () => {
    const t = await twoLists()
    await end(t.latest, 'fail', apiError(500, 'INTERNAL_ERROR'))
    for (const text of ['farmer01', FAIL]) expect(t.root.textContent).toContain(text)
    await end(t.old, 'fail', FORBIDDEN())
    expectCleared(t)
    await end(t.checks[0], 'ok', me(member1))
    expect([at(t), t.spinning()]).toEqual(['staff-only', 0])
  })

  it.each([['회수됨', member1], ['아직 관리자', admin]])(
    '이전 조회 403 → 최신 조회 200: 권한이 있을 때 보낸 조회로 다시 채우지 않는다: %s', async (_, user) => {
      const t = await twoLists()
      await end(t.old, 'fail', FORBIDDEN())
      await end(t.latest, 'ok', page(['farmer01']))
      expectCleared(t)
      await end(t.checks[0], 'ok', me(user))
      expectCleared(t)
      expect([at(t), t.spinning()]).toEqual([user.is_staff ? 'ops-members' : 'staff-only', 0])
      if (!user.is_staff) return
      expect(t.root.textContent).toContain(FAIL)
      t.recover()
      await t.press('새로고침')
      expect(t.root.textContent).toContain('farmer01')
      expect(t.pressed()).toEqual(['전체']) // 받지 못한 조건이 남지 않는다
    })

  it.each([['old', 'latest'], ['latest', 'old']])('조회 두 개가 모두 403이면(%s 먼저) 권한은 한 번만 확인하고 한 번만 옮긴다', async (a, b) => {
    const t = await twoLists()
    await end(t[a], 'fail', FORBIDDEN())
    await end(t[b], 'fail', FORBIDDEN())
    expectCleared(t)
    for (const check of t.checks) await end(check, 'ok', me(member1))
    expect([at(t), t.auth.user.is_staff, t.spinning()]).toEqual(['staff-only', false, 0])
    expect([t.checks.length, t.lists.length, t.replace.mock.calls.length]).toEqual([1, 2, 1])
  })

  it.each([['열림', 'ok', false], ['파일을 받지 못함', 'fail', true]])(
    '안내 화면으로 옮기는 중에 온 403은 다시 확인하거나 옮기지 않는다: %s', async (_, how, notice) => {
      const t = await twoLists()
      const moving = {}
      t.replace.mockReturnValueOnce(new Promise((ok, fail) => Object.assign(moving, { ok, fail })))
      await end(t.old, 'fail', FORBIDDEN())
      await end(t.checks[0], 'ok', me(member1))
      await end(t.latest, 'fail', FORBIDDEN())
      await end(moving, how, new Error('chunk'))
      expect([t.checks.length, t.replace.mock.calls.length, t.spinning()]).toEqual([1, 1, 0])
      expect(t.root.textContent.includes(FAIL)).toBe(notice)
    })

  it.each([['old', 'latest'], ['latest', 'old']])('조회 하나는 500, 최신은 200이면(%s 먼저) 최신 목록만 남고 권한은 확인하지 않는다', async (...order) => {
    const t = await twoLists()
    for (const which of order) {
      if (which === 'old') await end(t.old, 'fail', apiError(500, 'INTERNAL_ERROR'))
      else await end(t.latest, 'ok', page(['banned01']))
    }
    expect(t.root.textContent).toContain('banned01')
    expect(t.root.textContent).not.toContain(FAIL)
    expect([t.pressed(), t.checks.length, t.spinning()]).toEqual([['정지'], 0, 0])
  })

  it('이전 조회가 CSRF_FAILED면 권한 회수로 보지 않는다', async () => {
    const t = await twoLists()
    await end(t.old, 'fail', apiError(403, 'CSRF_FAILED'))
    expect([t.checks.length, t.auth.user.is_staff]).toEqual([0, true])
    expect(t.root.textContent).toContain('farmer01')
    await end(t.latest, 'ok', page(['banned01']))
    expect(t.root.textContent).toContain('banned01')
  })

  it('이전 조회가 401이면 회원 정보를 지우고, 최신 조회가 성공해도 다시 보이지 않는다', async () => {
    const t = await twoLists()
    await end(t.old, 'fail', apiError(401, 'NOT_AUTHENTICATED'))
    await end(t.latest, 'ok', page(['farmer01']))
    expectCleared(t)
    expect([t.checks.length, at(t), t.spinning()]).toEqual([0, 'ops-members', 0])
  })

  // ── 겹친 권한 확인: 나중 확인이 먼저 끝나고, 이전 확인이 늦게 끝난다 ──
  it.each([
    ['관리자 확인 뒤 늦은 실패', me(admin), 'fail', new Error('Network Error'), true],
    ['회수 확인 뒤 늦은 관리자 응답', me(member1), 'ok', me(admin), false],
  ])('이전 권한 확인이 확인된 권한을 되돌리지 않는다: %s', async (_, newest, how, late, staff) => {
    const t = await twoLists()
    await end(t.old, 'fail', FORBIDDEN())
    await end(t.latest, 'fail', FORBIDDEN())
    await end(t.checks.at(-1), 'ok', newest)
    if (t.checks.length > 1) await end(t.checks[0], how, late)
    expect([t.auth.user.is_staff, at(t)]).toEqual([staff, staff ? 'ops-members' : 'staff-only'])
    expect(t.checks).toHaveLength(1) // 확인하는 중이면 그 결과를 함께 쓴다
    expectCleared(t)
  })

  it.each([
    ['로그아웃', (t) => t.auth.logout(), null],
    ['다른 관리자 로그인', (t) => t.auth.login('admin2', 'pw'), { username: 'admin2', is_staff: true }],
    ['같은 아이디로 재로그인', (t) => t.auth.login('admin1', 'pw'), admin],
    ['화면 이탈', (t) => t.app.unmount(), admin],
  ])('겹친 권한 확인을 기다리는 동안 떠나면 결과를 쓰지 않는다: %s', async (_, leave, user) => {
    const t = await twoLists()
    http.post.mockResolvedValue({ data: { data: user } })
    await end(t.old, 'fail', FORBIDDEN())
    await end(t.latest, 'fail', FORBIDDEN())
    await leave(t)
    for (const check of t.checks) await end(check, 'fail', new Error('Network Error'))
    expect(t.auth.user).toEqual(user)
    expect(t.replace).not.toHaveBeenCalled()
  })

  it('확인하는 동안 다시 로그인했으면, 새 로그인의 403은 이전 확인을 기다리지 않고 새로 확인한다', async () => {
    const t = await twoLists()
    http.post.mockResolvedValue({ data: { data: admin } })
    await end(t.old, 'fail', FORBIDDEN())
    await t.auth.logout()
    await t.auth.login('admin1', 'pw')
    await t.press('정지')
    await end(t.lists.at(-1), 'fail', FORBIDDEN())
    expect(t.checks).toHaveLength(2)
    await end(t.checks[1], 'ok', me(member1))
    expect(at(t)).toBe('staff-only')
  })

  it('권한 확인이 끝나면 다음 403은 새로 확인한다', async () => {
    const t = await twoLists()
    await end(t.old, 'fail', FORBIDDEN())
    await end(t.checks[0], 'ok', me(admin))
    await t.press('새로고침')
    await end(t.lists.at(-1), 'fail', FORBIDDEN())
    expect(t.checks).toHaveLength(2)
    await end(t.checks[1], 'fail', new Error('Network Error'))
    expect([at(t), t.auth.user.is_staff]).toEqual(['staff-only', false])
  })

  it('로그인이 풀리면(401) 회원 정보를 지우고, 이동은 인터셉터에 맡긴다', async () => {
    const t = await open([member(1, 'farmer01')])
    http.get.mockRejectedValue(apiError(401, 'NOT_AUTHENTICATED'))
    await t.press('새로고침')
    expect(t.root.textContent).not.toContain('farmer01')
    expect(t.router.currentRoute.value.name).toBe('ops-members')
    expect(http.get).not.toHaveBeenCalledWith('/users/me', expect.anything())
  })
})

it('정지된 회원이 로그인하면 정지됐다고 안내한다', async () => {
  http.post.mockRejectedValue(apiError(403, 'ACCOUNT_SUSPENDED', '이용이 정지된 계정입니다.'))
  const { router, draw } = setup(LoginView)
  await router.push('/login')
  const { root } = draw()
  root.all((n) => n.tag === 'input').forEach((n) => type(n, 'farmer01'))
  fire(root.all((n) => n.tag === 'form')[0], 'submit')
  await flush()
  expect(root.textContent).toContain('이용이 정지된 계정입니다.')
  expect(router.currentRoute.value.name).toBe('login')
})

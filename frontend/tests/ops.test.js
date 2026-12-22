import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import http from '@/api/http'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import router from '@/router'
import { requireAuth } from '@/router/guards'
import { useAuthStore } from '@/stores/auth'
import { isUsageHigh, runStatus, usagePercent } from '@/utils/ops'
import MyPageView from '@/views/MyPageView.vue'
import OpsView from '@/views/OpsView.vue'
import { fire, mount } from './helpers/render'

vi.mock('@/api/http', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
// 실제 라우트 설정(router/index.js)을 쓰려고, 브라우저 주소창이 필요한 부분만 메모리 방식으로 바꾼다
vi.mock('vue-router', async (original) => {
  const m = await original()
  return { ...m, createWebHistory: m.createMemoryHistory }
})
vi.stubGlobal('localStorage', { getItem: () => null, setItem() {} }) // 옆 메뉴 접힘 상태
vi.stubGlobal('document', { documentElement: { dataset: {} } }) // 옆 메뉴의 다크 모드 스위치

// 요청 → 내 정보 → 화면 이동까지 이어진 일이 모두 끝나게 기다린다
const flush = async () => {
  for (let i = 0; i < 3; i++) await new Promise((resolve) => setTimeout(resolve))
}
beforeEach(() => {
  setActivePinia(createPinia())
  http.get.mockReset()
})

describe('운영 현황 접근 (REQ-OPS-001)', () => {
  // 실제 라우트 설정(router/index.js)의 meta를 그대로 쓰고 화면만 비운다
  async function go(user, path) {
    http.get.mockImplementation(async (url) => {
      if (url !== '/users/me') return {}
      if (!user) throw Object.assign(new Error('401'), { response: { status: 401 } })
      return { data: { data: user } }
    })
    setActivePinia(createPinia())
    const test = createRouter({
      history: createMemoryHistory(),
      routes: router.getRoutes().map(({ path, name, meta }) => ({ path, name, meta, component: { render: () => null } })),
    })
    test.beforeEach(requireAuth)
    await test.push(path)
    const { name, params, query } = test.currentRoute.value
    return { at: params.kind ?? name, next: query.next }
  }
  const member = { username: 'farmer01', is_staff: false }

  it('관리자만 들어가고, 일반 회원은 관리자 전용 안내로 간다', async () => {
    expect((await go({ username: 'admin1', is_staff: true }, '/ops')).at).toBe('ops')
    expect((await go(member, '/ops')).at).toBe('staff-only')
    expect((await go({ username: 'admin1', is_staff: true }, '/ops/members')).at).toBe('ops-members')
    expect((await go(member, '/ops/members')).at).toBe('staff-only')
  })

  it('일반 회원은 다른 회원 전용 화면에 그대로 들어간다', async () => {
    expect((await go(member, '/mypage')).at).toBe('mypage')
    expect((await go(member, '/sales')).at).toBe('sales')
  })

  it('비회원은 로그인 안내로 가고 돌아올 주소가 남는다', async () => {
    expect(await go(null, '/ops')).toEqual({ at: 'login-required', next: '/ops' })
    expect(await go(null, '/mypage?tab=1')).toEqual({ at: 'login-required', next: '/mypage?tab=1' })
  })
})

describe('운영 현황 계산', () => {
  it('사용률은 쓴 게 있으면 1% 이상, 한도 전이면 99% 이하', () => {
    expect([0, 3, 5000, 9999, 10000, 12000].map((n) => usagePercent(n, 10000))).toEqual([0, 1, 50, 99, 100, 100])
    expect([7999, 8000].map((n) => isUsageHigh(n, 10000))).toEqual([false, true])
  })
  it('모르는 결과 값은 그대로 보인다', () => {
    expect(runStatus('fail').label).toBe('실패')
    expect(runStatus('running').label).toBe('running')
  })
})

describe('운영 현황 화면', () => {
  const run = { source: 'at_settle', label: 'aT 정산', status: 'fail', target_date: '2026-12-21', row_count: 0,
    started_at: '2026-12-22T07:00:00+09:00', finished_at: '2026-12-22T07:01:00+09:00' }
  const body = {
    data: {
      sources: [{ ...run, last_success_at: null, calls_today: 320 }],
      usage: [{ label: 'aT 정산', used: 320, limit: 10000 }],
      failures: [{ ...run, id: 1, error_msg: 'timeout' }],
    },
    meta: { as_of: '2026-12-22T14:00:00+09:00', failure_days: 7, failure_total: 25 },
  }
  const admin = { username: 'admin1', is_staff: true }
  const apiError = (status, code) =>
    Object.assign(new Error(String(status)), { response: { status }, apiError: { status, code, message: '' } })

  // 응답을 url마다 정한다. replies.status·replies.me는 값(성공) 또는 Error(실패)
  async function open(replies) {
    http.get.mockImplementation(async (url) => {
      const reply = url === '/ops/collect-status' ? replies.status : replies.me
      if (reply instanceof Error) throw reply
      return { data: reply }
    })
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    auth.setUser(admin)
    const Empty = { render: () => null }
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/ops', name: 'ops', component: Empty },
        { path: '/ops/members', name: 'ops-members', component: Empty },
        { path: '/', name: 'dashboard', component: Empty },
        { path: '/error/:kind', name: 'error', component: Empty },
      ],
    })
    await router.push('/ops')
    const { app, root } = mount(OpsView, {}, (a) => a.use(pinia).use(router))
    await flush()
    const reload = async () => {
      fire(root.all((n) => n.tag === 'button')[0], 'click')
      await flush()
    }
    return { app, root, auth, router, replies, reload }
  }

  it('사용량·마지막 수집·실패 사유를 보여 준다', async () => {
    const { root } = await open({ status: body })
    for (const text of ['320', '하루 한도의 3%', '확인 필요 1곳', '마지막 성공 없음', '최신 1건', 'timeout'])
      expect(root.textContent).toContain(text)
  })

  it('기록이 없으면 없다고 보여 주고 사용량은 0건이다', async () => {
    const { root } = await open({
      status: {
        data: { sources: [], usage: [{ label: 'aT 정산', used: 0, limit: 10000 }], failures: [] },
        meta: { ...body.meta, failure_total: 0 },
      },
    })
    for (const text of ['수집 기록이 없습니다', '실패한 수집이 없습니다', '0/ 10,000건', '하루 한도의 0%'])
      expect(root.textContent).toContain(text)
    expect(root.textContent).not.toContain('확인 필요')
  })

  it('처음 조회가 500이면 안내하고, 다시 누르면 불러온다', async () => {
    const t = await open({ status: apiError(500, 'INTERNAL_ERROR') })
    expect(t.root.textContent).toContain('운영 현황을 불러오지 못했습니다.')
    t.replies.status = body
    await t.reload()
    expect(t.root.textContent).toContain('timeout')
    expect(t.root.textContent).not.toContain('불러오지 못했습니다')
  })

  it.each([
    ['네트워크 오류', apiError(0, null)],
    ['5xx', apiError(503, 'SERVICE_UNAVAILABLE')],
  ])('%s면 앞서 받은 값과 기준 시각이 남는다', async (_, error) => {
    const t = await open({ status: body })
    t.replies.status = error
    await t.reload()
    for (const text of ['운영 현황을 불러오지 못했습니다.', 'timeout', '기준'])
      expect(t.root.textContent).toContain(text)
    expect(t.router.currentRoute.value.name).toBe('ops')
    expect(t.auth.user.is_staff).toBe(true)
  })

  it.each([
    ['내 정보를 다시 받으면', { data: { ...admin, is_staff: false } }],
    ['내 정보를 못 받아도', new Error('Network Error')],
  ])('관리자에서 해제된 뒤 새로고침하면(403) 운영 정보를 지우고 안내 화면으로 간다: %s', async (_, me) => {
    const t = await open({ status: body })
    Object.assign(t.replies, { status: apiError(403, 'FORBIDDEN'), me })
    await t.reload()
    expect(t.root.textContent).not.toContain('timeout')
    expect(t.root.textContent).not.toContain('320')
    expect(t.auth.user).toEqual({ ...admin, is_staff: false }) // 메뉴는 이 값으로 숨는다
    expect(t.router.currentRoute.value.params.kind).toBe('staff-only')
  })

  it('확인해 보니 아직 관리자면 안내하고, 다음 403에서 다시 확인한다', async () => {
    const t = await open({ status: body })
    Object.assign(t.replies, { status: apiError(403, 'FORBIDDEN'), me: { data: admin } })
    await t.reload()
    expect(t.root.textContent).toContain('운영 현황을 불러오지 못했습니다.')
    expect(t.router.currentRoute.value.name).toBe('ops')
    t.replies.me = { data: { ...admin, is_staff: false } }
    await t.reload()
    expect(t.router.currentRoute.value.params.kind).toBe('staff-only')
  })

  it('403을 기다리는 동안 다른 화면으로 갔으면 끌고 가지 않는다', async () => {
    const t = await open({ status: body })
    Object.assign(t.replies, { status: apiError(403, 'FORBIDDEN'), me: { data: { ...admin, is_staff: false } } })
    fire(t.root.all((n) => n.tag === 'button')[0], 'click')
    t.app.unmount()
    await t.router.push('/')
    await flush()
    expect(t.router.currentRoute.value.name).toBe('dashboard')
    expect(http.get).not.toHaveBeenCalledWith('/users/me', expect.anything())
    expect(t.auth.user).toEqual(admin) // 떠난 화면의 응답으로 권한을 바꾸지 않는다. 다시 들어오면 그때 403으로 안내한다
  })

  // 403 자체가 계정이 바뀐 뒤에 온 경우. 화면이 아직 떠 있어도(이동 중) 지금 계정을 건드리지 않는다
  it.each([
    ['로그아웃', null],
    ['다른 관리자 로그인', { username: 'admin2', is_staff: true }],
    ['일반 회원 로그인', { username: 'farmer02', is_staff: false }],
    ['같은 아이디로 다시 로그인', admin],
  ])('늦게 온 이전 로그인의 403이 지금 계정을 바꾸지 않는다: %s', async (_, now) => {
    const t = await open({ status: body })
    let fail
    http.get.mockImplementation((url) =>
      url === '/users/me' ? Promise.reject(new Error('Network Error')) : new Promise((_, reject) => (fail = reject)))
    http.post.mockResolvedValue({ data: { data: now } })
    await t.reload()
    await t.auth.logout()
    if (now) await t.auth.login(now.username, 'pw')
    fail(apiError(403, 'FORBIDDEN'))
    await flush()
    expect(t.auth.user).toEqual(now)
    expect(t.router.currentRoute.value.name).toBe('ops')
    expect(http.get).not.toHaveBeenCalledWith('/users/me', expect.anything())
  })

  // 403 뒤의 내 정보 조회가 늦게 끝나는 사이에 로그아웃하거나 다른 계정으로 로그인한 경우
  const memberB = { username: 'farmer02', is_staff: true }
  it.each([
    ['로그아웃, 늦은 성공', null, { data: { ...admin, is_staff: false } }],
    ['로그아웃, 늦은 실패', null, new Error('Network Error')],
    ['다른 계정 로그인, 늦은 성공', memberB, { data: { ...admin, is_staff: false } }],
    ['다른 계정 로그인, 늦은 401', memberB, Object.assign(new Error('401'), { response: { status: 401 } })],
    ['다른 계정 로그인, 늦은 실패', memberB, new Error('Network Error')],
  ])('늦게 온 이전 계정의 내 정보가 지금 로그인 상태를 바꾸지 않는다: %s', async (_, now, late) => {
    const t = await open({ status: body })
    let finish
    const waiting = new Promise((resolve) => (finish = resolve))
    http.get.mockImplementation(async (url) => {
      if (url === '/ops/collect-status') throw apiError(403, 'FORBIDDEN')
      await waiting
      if (late instanceof Error) throw late
      return { data: late }
    })
    await t.reload()
    t.auth.setUser(now)
    t.app.unmount()
    await t.router.push('/')
    finish()
    await flush()
    expect(t.auth.user).toEqual(now)
    expect(t.router.currentRoute.value.name).toBe('dashboard')
  })

  it.each([
    ['로그아웃', null],
    ['다른 계정 로그인', { username: 'farmer02', is_staff: false }],
  ])('다른 화면을 불러오는 중에 늦은 응답이 와도 그 이동을 덮어쓰지 않는다: %s', async (_, now) => {
    const t = await open({ status: body })
    let finishMe, finishLogin
    const me = new Promise((resolve) => (finishMe = resolve))
    const loginView = new Promise((resolve) => (finishLogin = resolve))
    t.router.addRoute({ path: '/login', name: 'login', component: () => loginView })
    http.get.mockImplementation((url) =>
      url === '/users/me' ? me : Promise.reject(apiError(403, 'FORBIDDEN')))
    await t.reload()
    t.auth.setUser(now)
    const moving = t.router.push({ name: 'login' }) // 화면 파일을 받는 중이라 운영 현황이 아직 떠 있다
    finishMe({ data: { data: { ...admin, is_staff: false } } })
    await flush()
    finishLogin({ render: () => null })
    await moving
    await flush()
    expect(t.router.currentRoute.value.name).toBe('login')
    expect(t.auth.user).toEqual(now)
  })

  it('403 뒤 내 정보 조회에서 로그인이 풀린 것을 알면 빈 화면 대신 안내를 보여 준다', async () => {
    const t = await open({ status: body })
    Object.assign(t.replies, {
      status: apiError(403, 'FORBIDDEN'),
      me: Object.assign(new Error('401'), { response: { status: 401 } }),
    })
    await t.reload()
    expect(t.auth.user).toBe(null)
    expect(t.root.textContent).not.toContain('timeout')
    expect(t.root.textContent).toContain('운영 현황을 불러오지 못했습니다.')
  })

  it('로그인이 풀리면(401) 운영 정보를 지우고, 이동은 인터셉터에 맡긴다', async () => {
    const t = await open({ status: body })
    t.replies.status = apiError(401, 'NOT_AUTHENTICATED')
    await t.reload()
    expect(t.root.textContent).not.toContain('timeout')
    expect(t.router.currentRoute.value.name).toBe('ops')
    expect(http.get).not.toHaveBeenCalledWith('/users/me', expect.anything())
  })
})

describe('관리자 메뉴', () => {
  // 실제 메뉴 화면을 실제 라우트 이름으로 그린다
  async function links(Component, is_staff) {
    const user = { username: 'u1', is_staff, sido: '충청남도', sigungu: '천안시', interest_items: [], interest_markets: [],
      transport_cost_per_km: null, storage_cost_per_week: null, loss_rate: 0, chat_remaining_today: 20, email: 'a@b.c' }
    http.get.mockImplementation(async (url) => ({ data: { data: url === '/users/me' ? user : [] } }))
    const pinia = createPinia()
    setActivePinia(pinia)
    useAuthStore().setUser(user)
    const { root } = mount(Component, {}, (a) => a.use(pinia).use(router))
    await flush()
    expect(root.textContent).toContain('로그아웃') // 로그인한 메뉴가 그려졌는지
    return root.all((n) => n.tag === 'a' && n.props.href === '/ops').length
  }

  it.each([['PC 옆 메뉴', AppSidebar], ['내 정보(모바일)', MyPageView]])('%s: 관리자에게만 보인다', async (_, Component) => {
    expect(await links(Component, true)).toBe(1)
    expect(await links(Component, false)).toBe(0)
  })
})

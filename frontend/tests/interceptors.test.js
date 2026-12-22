import axios, { AxiosError } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import appHttp from '@/api/http'
import { fieldErrors, RETRY_LATER, setupInterceptors } from '@/api/interceptors'
import { useAuthStore } from '@/stores/auth'

// 실제 서버 대신 가짜 adapter를 끼운 axios 인스턴스를 만든다.
// replies: 호출 순서대로 돌려줄 응답 목록. { status, data } 또는 'network'(서버에 닿지 못함)
// session: 지금 로그인 번호. 응답을 기다리는 동안 계정이 바뀐 상황은 값을 바꿔 흉내 낸다
function makeHttp(replies, session = () => 1) {
  const calls = []
  const http = axios.create({
    baseURL: '/api',
    adapter: async (config) => {
      calls.push(`${config.method.toUpperCase()} ${config.url}`)
      const reply = replies.shift()
      if (reply === 'network') throw new AxiosError('Network Error', 'ERR_NETWORK', config)
      const response = { status: reply.status, statusText: '', data: reply.data, headers: {}, config }
      if (reply.status >= 400) throw new AxiosError('fail', 'ERR_BAD_RESPONSE', config, null, response)
      return response
    },
  })
  const hooks = { onUnauthenticated: vi.fn(), notify: vi.fn(), session }
  setupInterceptors(http, hooks)
  return { http, calls, hooks }
}

const fail = (status, code, details) => ({ status, data: { error: { code, message: '메시지', details } } })

describe('응답 인터셉터', () => {
  it('401 NOT_AUTHENTICATED면 로그인 화면으로 보낸다', async () => {
    const { http, hooks } = makeHttp([fail(401, 'NOT_AUTHENTICATED')])
    const err = await http.get('/users/me').catch((e) => e)
    expect(hooks.onUnauthenticated).toHaveBeenCalledTimes(1)
    expect(err.apiError.code).toBe('NOT_AUTHENTICATED')
  })

  it('요청한 뒤 로그아웃하거나 다시 로그인했으면, 늦게 온 이전 요청의 401은 무시한다', async () => {
    let now = 1
    const { http, hooks } = makeHttp([fail(401, 'NOT_AUTHENTICATED'), fail(401, 'NOT_AUTHENTICATED')], () => now)
    const late = http.get('/ops/members').catch((e) => e)
    await Promise.resolve() // 요청이 번호를 적고 나간 뒤
    now = 2
    expect((await late).apiError.status).toBe(401)
    expect(hooks.onUnauthenticated).not.toHaveBeenCalled()
    await http.get('/ops/members').catch(() => {}) // 지금 로그인의 401은 그대로 처리한다
    expect(hooks.onUnauthenticated).toHaveBeenCalledTimes(1)
  })

  it('skipAuthRedirect를 준 요청은 401이어도 보내지 않는다', async () => {
    const { http, hooks } = makeHttp([fail(401, 'NOT_AUTHENTICATED')])
    await http.get('/users/me', { skipAuthRedirect: true }).catch(() => {})
    expect(hooks.onUnauthenticated).not.toHaveBeenCalled()
  })

  it('로그인 실패(401 INVALID_CREDENTIALS)는 화면에 맡기고 이동하지 않는다', async () => {
    const { http, hooks } = makeHttp([fail(401, 'INVALID_CREDENTIALS')])
    await http.post('/auth/login').catch(() => {})
    expect(hooks.onUnauthenticated).not.toHaveBeenCalled()
  })

  it('403 CSRF_FAILED면 CSRF를 다시 받고 원래 요청을 한 번 재시도한다', async () => {
    const { http, calls } = makeHttp([fail(403, 'CSRF_FAILED'), { status: 204 }, { status: 200, data: { data: 'ok' } }])
    const res = await http.post('/auth/logout')
    expect(res.data.data).toBe('ok')
    expect(calls).toEqual(['POST /auth/logout', 'GET /auth/csrf', 'POST /auth/logout'])
  })

  it('재시도도 CSRF_FAILED면 더 반복하지 않고 실패를 넘긴다', async () => {
    const { http, calls } = makeHttp([fail(403, 'CSRF_FAILED'), { status: 204 }, fail(403, 'CSRF_FAILED')])
    const err = await http.post('/auth/logout').catch((e) => e)
    expect(err.apiError.code).toBe('CSRF_FAILED')
    expect(calls).toHaveLength(3)
  })

  it('403 FORBIDDEN은 재시도하지 않는다', async () => {
    const { http, calls } = makeHttp([fail(403, 'FORBIDDEN')])
    await http.patch('/sales/1').catch(() => {})
    expect(calls).toEqual(['PATCH /sales/1'])
  })

  it('429면 retry_after_seconds를 안내한다', async () => {
    const { http, hooks } = makeHttp([fail(429, 'RATE_LIMITED', { retry_after_seconds: 30 })])
    await http.get('/prices').catch(() => {})
    expect(hooks.notify).toHaveBeenCalledWith('요청이 너무 많습니다. 30초 후 다시 시도해 주세요.')
  })

  it('5xx면 "잠시 후 다시 시도" 토스트를 띄운다', async () => {
    const { http, hooks } = makeHttp([fail(500, 'INTERNAL_ERROR')])
    await http.get('/prices').catch(() => {})
    expect(hooks.notify).toHaveBeenCalledWith(RETRY_LATER)
  })

  it('503 DATA_NOT_READY는 화면이 "준비 중"을 안내하므로 토스트를 띄우지 않는다', async () => {
    const { http, hooks } = makeHttp([fail(503, 'DATA_NOT_READY')])
    const err = await http.get('/prices/realtime').catch((e) => e)
    expect(hooks.notify).not.toHaveBeenCalled()
    expect(err.apiError.code).toBe('DATA_NOT_READY')
  })

  it('백엔드가 꺼져 프록시가 본문 없는 502를 줘도 토스트를 띄운다', async () => {
    const { http, hooks } = makeHttp([{ status: 502, data: '' }])
    const err = await http.get('/prices').catch((e) => e)
    expect(hooks.notify).toHaveBeenCalledWith(RETRY_LATER)
    expect(err.apiError.code).toBeNull()
  })

  it('서버에 닿지 못해도(네트워크 오류) 토스트를 띄운다', async () => {
    const { http, hooks } = makeHttp(['network'])
    await http.get('/prices').catch(() => {})
    expect(hooks.notify).toHaveBeenCalledWith(RETRY_LATER)
  })

  it('400 VALIDATION_ERROR의 details를 입력칸별로 꺼낼 수 있고, 토스트는 띄우지 않는다', async () => {
    const details = { username: ['이미 사용 중인 아이디입니다.'] }
    const { http, hooks } = makeHttp([fail(400, 'VALIDATION_ERROR', details)])
    const err = await http.post('/auth/signup').catch((e) => e)
    expect(fieldErrors(err)).toEqual(details)
    expect(hooks.notify).not.toHaveBeenCalled()
  })

  it('VALIDATION_ERROR가 아니면 fieldErrors는 빈 객체다', async () => {
    const { http } = makeHttp([fail(500, 'INTERNAL_ERROR')])
    const err = await http.get('/prices').catch((e) => e)
    expect(fieldErrors(err)).toEqual({})
  })
})

// 실제 http·인터셉터·auth 스토어를 main.js처럼 잇고, 서버만 가짜로 둔다
describe('CSRF 재시도와 계정 변경', () => {
  const onUnauthenticated = vi.fn()
  setupInterceptors(appHttp, { onUnauthenticated, notify: vi.fn(), session: () => useAuthStore().session })
  beforeEach(() => {
    setActivePinia(createPinia())
    onUnauthenticated.mockReset()
  })

  const stay = async () => {}
  const loginAs = (name) => async (auth) => {
    await auth.logout()
    await auth.login(name, 'pw')
  }

  // when: 'before' = 첫 요청의 CSRF_FAILED가 오기 전, 'during' = 토큰을 새로 받는 동안 change를 한다
  async function run({ change, when, target = 'PATCH /ops/members/1', retry = { status: 200, data: { data: 'ok' } } }) {
    let open
    const gate = new Promise((resolve) => (open = resolve))
    const calls = []
    const tries = () => calls.filter((c) => c === target).length
    appHttp.defaults.adapter = async (config) => {
      const key = `${config.method.toUpperCase()} ${config.url}`
      calls.push(key)
      let reply = { status: 204 }
      if (key === 'POST /auth/login') reply = { status: 200, data: { data: { username: JSON.parse(config.data).username } } }
      if (key === 'GET /auth/csrf' && when === 'during') await gate
      if (key === target) {
        reply = tries() === 1 ? fail(403, 'CSRF_FAILED') : retry
        if (tries() === 1 && when === 'before') await gate
      }
      const response = { status: reply.status, statusText: '', data: reply.data, headers: {}, config }
      if (reply.status >= 400) throw new AxiosError('fail', 'ERR_BAD_RESPONSE', config, null, response)
      return response
    }
    const auth = useAuthStore()
    await auth.login('admin1', 'pw')
    const [method, url] = target.split(' ')
    const waiting = appHttp({ method, url, data: { is_active: false } }).then(() => 'ok', (e) => e.apiError.code)
    await new Promise((resolve) => setTimeout(resolve))
    await change(auth)
    open()
    const result = await waiting
    const refreshed = calls.filter((c) => c === 'GET /auth/csrf').length
    return { result, counts: [Math.min(tries(), 1), refreshed, tries() - 1], user: auth.user?.username ?? null }
  }

  // counts: [첫 요청, 토큰 갱신, 다시 보낸 요청]
  it.each([
    ['같은 로그인', stay, 'during', [1, 1, 1], 'ok', 'admin1'],
    ['응답 전 계정 변경', loginAs('admin2'), 'before', [1, 0, 0], 'CSRF_FAILED', 'admin2'],
    ['응답 전 로그아웃', (auth) => auth.logout(), 'before', [1, 0, 0], 'CSRF_FAILED', null],
    ['갱신 중 계정 변경', loginAs('admin2'), 'during', [1, 1, 0], 'CSRF_FAILED', 'admin2'],
    ['갱신 중 로그아웃', (auth) => auth.logout(), 'during', [1, 1, 0], 'CSRF_FAILED', null],
    ['갱신 중 같은 아이디로 재로그인', loginAs('admin1'), 'during', [1, 1, 0], 'CSRF_FAILED', 'admin1'],
  ])('이전 로그인의 변경 요청은 다시 보내지 않는다: %s', async (_, change, when, counts, result, user) => {
    for (const target of ['PATCH /ops/members/1', 'POST /sales', 'DELETE /sales/1'])
      expect(await run({ change, when, target })).toEqual({ result, counts, user })
    expect(onUnauthenticated).not.toHaveBeenCalled()
  })

  it('같은 로그인에서 다시 보낸 요청이 또 CSRF_FAILED면 거기서 멈춘다', async () => {
    const t = await run({ change: stay, when: 'during', retry: fail(403, 'CSRF_FAILED') })
    expect(t).toEqual({ result: 'CSRF_FAILED', counts: [1, 1, 1], user: 'admin1' })
  })

  it('같은 로그인에서 다시 보낸 요청이 401이면 로그인 화면으로 보낸다', async () => {
    const t = await run({ change: stay, when: 'during', retry: fail(401, 'NOT_AUTHENTICATED') })
    expect(t).toMatchObject({ result: 'NOT_AUTHENTICATED', counts: [1, 1, 1] })
    expect(onUnauthenticated).toHaveBeenCalledTimes(1)
  })
})

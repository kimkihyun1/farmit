import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import http from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { filterMarkets, isInterestMarket, profileForm, profilePatch } from '@/utils/profile'

vi.mock('@/api/http', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }))

// docs/api.md 2.1 GET·PATCH·DELETE /api/users/me (SCR-015 내 정보)
const me = {
  id: 2,
  username: 'farmer01',
  sido: '충청북도',
  sigungu: '충주시',
  interest_items: [{ item_id: 10, name: '사과' }],
  interest_markets: [{ market_id: '110001', name: '서울가락' }],
  transport_cost_per_km: null,
  storage_cost_per_week: 3000,
  loss_rate: 0,
  chat_remaining_today: 20,
}

describe('이메일 (아이디·비밀번호 찾기용)', () => {
  it('이메일이 없는 옛 회원은 빈 칸으로 보여 주고, 비워 둔 채 저장해도 보내지 않는다', () => {
    expect(profileForm(me).email).toBe('')
    expect(profilePatch(profileForm(me))).not.toHaveProperty('email')
  })

  it('이메일이 있으면 앞뒤 공백을 지우고 PATCH 본문에 담는다', () => {
    const form = profileForm({ ...me, email: 'farmer01@example.com' })
    expect(form.email).toBe('farmer01@example.com')
    expect(profilePatch({ ...form, email: ' new@example.com ' }).email).toBe('new@example.com')
  })
})

describe('내 정보 폼 ↔ PATCH 본문', () => {
  it('비어 있는 숫자(null)는 빈 칸으로 보여 준다', () => {
    const form = profileForm(me)
    expect(form.transport_cost_per_km).toBe('')
    expect(form.storage_cost_per_week).toBe(3000)
    expect(form.loss_rate).toBe(0)
  })

  it('관심 품목·시장은 id 목록으로, 빈 숫자 칸은 보내지 않는다 (서버가 null을 받지 않음)', () => {
    expect(profilePatch(profileForm(me))).toEqual({
      sido: '충청북도',
      sigungu: '충주시',
      interest_item_ids: [10],
      interest_market_ids: ['110001'],
      storage_cost_per_week: 3000,
      loss_rate: 0, // 0은 빈 칸이 아니다
    })
  })
})

describe('관심 시장 검색', () => {
  const markets = [
    { market_id: '110001', name: '서울가락', sido: '서울특별시' },
    { market_id: '370101', name: '안동', sido: '경상북도' },
    { market_id: '370401', name: '구미', sido: '경상북도' },
  ]
  it('시장 이름이나 시도 일부로 찾고, 검색어가 없으면 빈 목록', () => {
    expect(filterMarkets(markets, '가락').map((m) => m.name)).toEqual(['서울가락'])
    expect(filterMarkets(markets, ' 경상 ').map((m) => m.name)).toEqual(['안동', '구미'])
    expect(filterMarkets(markets, '')).toEqual([])
  })
})

describe('회원 탈퇴 (auth 스토어)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    http.delete.mockReset()
  })

  it('비밀번호를 본문에 담아 보내고, 성공하면 비로그인이 된다', async () => {
    http.delete.mockResolvedValue({ status: 204 })
    const auth = useAuthStore()
    auth.setUser(me)
    await auth.withdraw('apple2026!')
    expect(http.delete).toHaveBeenCalledWith('/users/me', { data: { password: 'apple2026!' } })
    expect(auth.isLoggedIn).toBe(false)
  })

  it('비밀번호가 틀리면 오류를 던지고 로그인 상태를 유지한다', async () => {
    const err = Object.assign(new Error('401'), { apiError: { code: 'INVALID_CREDENTIALS' } })
    http.delete.mockRejectedValue(err)
    const auth = useAuthStore()
    auth.setUser(me)
    await expect(auth.withdraw('wrong')).rejects.toBe(err)
    expect(auth.isLoggedIn).toBe(true)
  })
})

describe('관심 시장 ★ (시장 비교 표·당일 경매가 표 공통, InterestMarketStar)', () => {
  it('비회원·관심 시장 없는 회원은 표시하지 않고, 추가·삭제를 바로 따른다', () => {
    expect(isInterestMarket(null, '110001')).toBe(false)
    expect(isInterestMarket({ interest_markets: [] }, '110001')).toBe(false)
    const user = { interest_markets: [{ market_id: '110001', name: '서울가락' }] }
    expect(isInterestMarket(user, '110001')).toBe(true)
    expect(isInterestMarket(user, '250001')).toBe(false)
    user.interest_markets = [] // 내 정보에서 빼고 저장하면 auth.user가 이 값으로 바뀐다
    expect(isInterestMarket(user, '110001')).toBe(false)
  })
})

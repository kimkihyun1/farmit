import { describe, expect, it } from 'vitest'
import { SECTIONS, isPage, sectionOf, visibleSections } from '@/constants/navigation'

// router/index.js의 회원 전용 화면 (requiresAuth)
const MEMBER_ONLY = new Set(['recommend', 'sales', 'myfarm', 'diagnose', 'chat', 'alerts'])
const isMemberOnly = (name) => MEMBER_ONLY.has(name)

describe('공통 메뉴 (docs/screens.md 1절)', () => {
  it('로그인하면 6개 묶음과 그 안의 화면이 모두 보인다', () => {
    const s = visibleSections(true, isMemberOnly)
    expect(s.map((x) => x.label)).toEqual(['오늘', '시세', '판매', '농사', '도움', '커뮤니티'])
    expect(s.find((x) => x.key === 'community').pages.map((p) => p.name)).toEqual(['community-free', 'community-suggest'])
    expect(s.find((x) => x.key === 'today').pages.map((p) => p.name)).toEqual(['dashboard', 'alerts'])
    expect(s.find((x) => x.key === 'farm').pages.map((p) => p.name)).toEqual(['myfarm', 'farming', 'diagnose'])
  })

  it('비회원에게는 회원 전용 화면을 숨기고, 다 숨겨진 묶음은 뺀다 (REQ-USR-002)', () => {
    const s = visibleSections(false, isMemberOnly)
    expect(s.map((x) => x.key)).toEqual(['today', 'market', 'farm', 'help', 'community']) // 커뮤니티는 읽기 공개
    expect(s.find((x) => x.key === 'today').pages.map((p) => p.name)).toEqual(['dashboard']) // 알림은 회원 전용
    expect(s.find((x) => x.key === 'farm').pages.map((p) => p.name)).toEqual(['farming']) // 증상 진단은 회원 전용
    expect(s.find((x) => x.key === 'help').pages.map((p) => p.name)).toEqual(['search']) // AI 챗봇은 회원 전용
  })

  it('라우트가 속한 묶음을 찾는다 (메뉴 밖 화면은 null)', () => {
    expect(sectionOf(SECTIONS, 'cases').key).toBe('market')
    expect(sectionOf(SECTIONS, 'sales').key).toBe('sell')
    expect(sectionOf(SECTIONS, 'mypage')).toBeNull()
    expect(sectionOf(SECTIONS, 'community-suggest-post').key).toBe('community') // 글 상세·쓰기도 커뮤니티 메뉴
  })

  it('딸린 화면(알림 상세)은 원래 화면의 메뉴가 켜진다', () => {
    expect(sectionOf(SECTIONS, 'alert-detail').key).toBe('today')
    const alerts = SECTIONS[0].pages[1]
    expect(isPage(alerts, 'alert-detail')).toBe(true)
    expect(isPage(alerts, 'dashboard')).toBe(false)
  })
})

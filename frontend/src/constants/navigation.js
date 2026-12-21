// 공통 메뉴 (docs/screens.md 1절). 사용자가 하려는 일 기준으로 6개 묶음, 묶음마다 화면을 둔다.
// 옆 메뉴(PC), 하단 탭 바(모바일), 묶음 안 탭(모바일)이 모두 이 목록 하나를 읽는다 → 메뉴를 바꿀 때는 여기만 고친다.
// pages[].name = 라우트 이름. 회원 전용 여부는 라우트 meta.requiresAuth에서 읽는다 (router/index.js).
// pages[].also = 그 화면에 딸린 화면의 라우트 이름 (예: 알림 상세는 알림에 속한다).
// tabLabel = 모바일 하단 탭 이름. 없으면 묶음의 첫 화면 이름을 쓴다 (커뮤니티는 첫 화면 '자유'보다 묶음 이름이 알기 쉽다).
export const SECTIONS = [
  {
    key: 'today',
    label: '오늘',
    icon: 'home',
    pages: [
      { name: 'dashboard', label: '홈' },
      { name: 'alerts', label: '알림', also: ['alert-detail'] },
    ],
  },
  {
    key: 'market',
    label: '시세',
    icon: 'chart',
    pages: [
      { name: 'prices', label: '가격 통계' },
      { name: 'cases', label: '날씨·사건 뒤 가격' },
    ],
  },
  {
    key: 'sell',
    label: '판매',
    icon: 'tag',
    pages: [
      { name: 'recommend', label: '판매 추천' },
      { name: 'sales', label: '판매 기록' },
    ],
  },
  {
    key: 'farm',
    label: '농사',
    icon: 'sprout',
    pages: [
      { name: 'myfarm', label: '내 농사' },
      { name: 'farming', label: '재배 정보' },
      { name: 'diagnose', label: '증상 진단' },
    ],
  },
  {
    key: 'help',
    label: '도움',
    icon: 'chat',
    pages: [
      { name: 'chat', label: 'AI 챗봇' },
      { name: 'search', label: '검색' },
    ],
  },
  {
    key: 'community',
    label: '커뮤니티',
    tabLabel: '커뮤니티',
    icon: 'people',
    pages: [
      { name: 'community-free', label: '자유', also: ['community-free-post', 'community-free-write', 'community-free-edit'] },
      {
        name: 'community-suggest',
        label: '건의사항',
        also: ['community-suggest-post', 'community-suggest-write', 'community-suggest-edit'],
      },
    ],
  },
]

/**
 * 지금 사용자에게 보일 메뉴. 회원 전용 화면은 로그인했을 때만 보이고(REQ-USR-002),
 * 보이는 화면이 하나도 없는 묶음은 통째로 숨긴다. 하단 탭을 누르면 묶음에서 첫 번째로 보이는 화면으로 간다.
 * isMemberOnly(routeName) → boolean
 */
export function visibleSections(isLoggedIn, isMemberOnly) {
  return SECTIONS.map((s) => ({ ...s, pages: s.pages.filter((p) => isLoggedIn || !isMemberOnly(p.name)) })).filter(
    (s) => s.pages.length,
  )
}

/** 라우트 이름이 그 화면(또는 딸린 화면)인가 */
export function isPage(page, routeName) {
  return page.name === routeName || !!page.also?.includes(routeName)
}

/** 라우트 이름이 속한 묶음 (없으면 null: 내 정보·약관·로그인 등) */
export function sectionOf(sections, routeName) {
  return sections.find((s) => s.pages.some((p) => isPage(p, routeName))) ?? null
}

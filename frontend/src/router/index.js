import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from '../views/DashboardView.vue'
import ErrorView from '../views/ErrorView.vue' // 오류 화면은 네트워크가 나빠도 떠야 하므로 처음부터 같이 싣는다
import { requireAuth } from './guards'
import { BOARD_LIST } from '../constants/community'

// 회원 전용 화면은 route에 meta: { requiresAuth: true }를 단다 (guards.js가 막는다). 접근 구분은 docs/screens.md 2절.
// meta.title은 빈 화면 제목과 메뉴 이름에 쓴다.
const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/',
      name: 'dashboard', // SCR-003 (K20: 알림·특수 상황 카드, 예측 카드 자리)
      component: DashboardView,
      // 비회원도 들어온다: 같은 화면이 기본 품목의 공개 홈으로 보인다 (K43, docs/screens.md 1절)
      meta: { title: '대시보드' },
    },
    {
      path: '/welcome', // SCR-018 소개 (공개 홈의 '서비스 소개' 링크로 온다)
      name: 'landing',
      component: () => import('../views/LandingView.vue'),
      meta: { title: '팜잇 소개' },
    },
    { path: '/prices', name: 'prices', component: () => import('../views/PriceView.vue'), meta: { title: '가격' } }, // SCR-004
    {
      path: '/recommend', // SCR-005
      name: 'recommend',
      component: () => import('../views/RecommendView.vue'),
      meta: { title: '판매 추천', requiresAuth: true },
    },
    {
      path: '/sales', // SCR-006
      name: 'sales',
      component: () => import('../views/SalesView.vue'),
      meta: { title: '판매 기록', requiresAuth: true },
    },
    {
      path: '/myfarm', // SCR-019 (K65)
      name: 'myfarm',
      component: () => import('../views/MyFarmView.vue'),
      meta: { title: '내 농사', requiresAuth: true },
    },
    { path: '/farming', name: 'farming', component: () => import('../views/FarmingView.vue'), meta: { title: '재배 정보' } }, // SCR-012
    {
      path: '/farming/diagnose', // SCR-013 (채팅 하루 한도를 같이 써서 회원 전용)
      name: 'diagnose',
      component: () => import('../views/DiagnoseView.vue'),
      meta: { title: '증상 진단', requiresAuth: true },
    },
    {
      path: '/chat', // SCR-011
      name: 'chat',
      component: () => import('../views/ChatView.vue'),
      meta: { title: '채팅', requiresAuth: true },
    },
    { path: '/search', name: 'search', component: () => import('../views/SearchView.vue'), meta: { title: '검색' } }, // SCR-014
    // 커뮤니티 (REQ-COM-001~004): 게시판마다 목록(SCR-020)·상세(SCR-021)·쓰기·수정(SCR-022). 읽기는 비회원도, 쓰기는 회원만
    ...BOARD_LIST.flatMap((b) => [
      {
        path: `/community/${b.slug}`,
        name: `community-${b.slug}`,
        component: () => import('../views/CommunityListView.vue'),
        props: { board: b.code },
        meta: { title: b.title },
      },
      {
        path: `/community/${b.slug}/write`,
        name: `community-${b.slug}-write`,
        component: () => import('../views/CommunityWriteView.vue'),
        props: { board: b.code },
        meta: { title: `${b.title} 글쓰기`, requiresAuth: true },
      },
      {
        path: `/community/${b.slug}/:id(\\d+)`,
        name: `community-${b.slug}-post`,
        component: () => import('../views/CommunityPostView.vue'),
        props: (route) => ({ board: b.code, id: Number(route.params.id) }),
        meta: { title: b.title },
      },
      {
        path: `/community/${b.slug}/:id(\\d+)/edit`,
        name: `community-${b.slug}-edit`,
        component: () => import('../views/CommunityWriteView.vue'),
        props: (route) => ({ board: b.code, id: Number(route.params.id) }),
        meta: { title: `${b.title} 글 수정`, requiresAuth: true },
      },
    ]),
    {
      path: '/alerts', // SCR-008
      name: 'alerts',
      component: () => import('../views/AlertListView.vue'),
      meta: { title: '알림', requiresAuth: true },
    },
    {
      path: '/alerts/:id(\\d+)', // SCR-009
      name: 'alert-detail',
      component: () => import('../views/AlertDetailView.vue'),
      props: true,
      meta: { title: '알림 상세', requiresAuth: true },
    },
    { path: '/cases', name: 'cases', component: () => import('../views/CaseView.vue'), meta: { title: '과거 사례' } }, // SCR-010
    {
      path: '/mypage', // SCR-015
      name: 'mypage',
      component: () => import('../views/MyPageView.vue'),
      meta: { title: '내 정보', requiresAuth: true },
    },
    {
      path: '/ops', // SCR-023 (관리자 전용. /admin은 Django 관리 화면이 쓴다)
      name: 'ops',
      component: () => import('../views/OpsView.vue'),
      meta: { title: '운영 현황', requiresAuth: true, requiresStaff: true },
    },
    {
      path: '/ops/members', // SCR-024 (관리자 전용)
      name: 'ops-members',
      component: () => import('../views/OpsMembersView.vue'),
      meta: { title: '회원 관리', requiresAuth: true, requiresStaff: true },
    },
    {
      // SCR-016 한 화면의 세 탭: terms(이용약관) · privacy(개인정보처리방침) · sources(데이터 출처)
      path: '/policies/:tab(terms|privacy|sources)',
      name: 'policies',
      component: () => import('../views/PolicyView.vue'),
      props: true,
      meta: { title: '약관·개인정보·데이터 출처' },
    },
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
      meta: { title: '로그인' },
    },
    {
      path: '/find-username', // 아이디 찾기: 가입한 이메일로 아이디를 보낸다
      name: 'find-username',
      component: () => import('../views/FindUsernameView.vue'),
      meta: { title: '아이디 찾기' },
    },
    {
      path: '/password-reset', // 비밀번호 찾기 1단계: 가입한 이메일로 재설정 링크를 보낸다
      name: 'password-reset',
      component: () => import('../views/PasswordResetRequestView.vue'),
      meta: { title: '비밀번호 찾기' },
    },
    {
      path: '/password-reset/confirm', // 2단계: 메일 링크(?uid=&token=)로 들어와 새 비밀번호를 정한다
      name: 'password-reset-confirm',
      component: () => import('../views/PasswordResetConfirmView.vue'),
      meta: { title: '비밀번호 재설정' },
    },
    {
      path: '/signup', // SCR-002
      name: 'signup',
      component: () => import('../views/SignupView.vue'),
      meta: { title: '회원가입' },
    },
    {
      // SCR-017 오류·안내. 화면에서 보낼 때: router.push({ name: 'error', params: { kind: 'chat-limit' } })
      path: '/error/:kind(login-required|server-error|chat-limit|staff-only)',
      name: 'error',
      component: ErrorView,
      props: true,
      meta: { title: '안내' },
    },
    {
      // 위 어느 주소에도 맞지 않으면 404 화면. 반드시 맨 마지막에 둔다
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: ErrorView,
      props: { kind: 'not-found' },
      meta: { title: '페이지 없음' },
    },
  ],
})

router.beforeEach(requireAuth)

export default router

<script setup>
import { RouterLink } from 'vue-router'
import { DATA_SOURCES } from '@/constants/dataSources'

// SCR-016 약관·개인정보·데이터 출처 (REQ-NFR-006·007). 정적 페이지라 API를 부르지 않는다.
// 탭은 주소(/policies/terms|privacy|sources)로 나눈다 → 하단 링크·회원가입 약관 링크가 바로 그 탭을 연다.
defineProps({
  tab: { type: String, required: true },
})

const TABS = [
  { key: 'terms', label: '이용약관' },
  { key: 'privacy', label: '개인정보처리방침' },
  { key: 'sources', label: '데이터 출처' },
]

// 약관·방침을 고치면 날짜도 바꾼다
const TERMS_DATE = '2026-11-17'
const PRIVACY_DATE = '2026-12-22'
</script>

<template>
  <section class="policy-view">
    <h1 class="page-title">약관·개인정보·데이터 출처</h1>

    <nav class="tabs" aria-label="약관·출처">
      <RouterLink
        v-for="t in TABS"
        :key="t.key"
        :to="{ name: 'policies', params: { tab: t.key } }"
        :class="{ active: tab === t.key }"
        :aria-current="tab === t.key ? 'page' : undefined"
      >
        {{ t.label }}
      </RouterLink>
    </nav>

    <!-- 이용약관 -->
    <article v-if="tab === 'terms'" class="card">
      <h2>이용약관</h2>
      <p class="muted">시행일 {{ TERMS_DATE }}</p>

      <h3>1. 서비스</h3>
      <p>
        팜잇은 농사를 막 시작한 농업인을 위한 도우미입니다. 도매시장 가격 통계, 가격 예측과 판매 추천, 날씨·사건 알림,
        재배 정보, 채팅 상담을 제공합니다. 교육 목적으로 만든 서비스로, 운영 기간이 끝나면 예고 후 종료될 수 있습니다.
      </p>

      <h3>2. 회원</h3>
      <ul>
        <li>회원가입은 이 약관과 개인정보처리방침에 동의한 뒤 할 수 있습니다.</li>
        <li>가격 통계·재배 정보·검색·날씨·사건 뒤 가격(과거 사례)은 회원가입 없이 볼 수 있습니다.</li>
        <li>회원은 내 정보 화면에서 언제든지 탈퇴할 수 있습니다.</li>
      </ul>

      <h3>3. 정보의 성격</h3>
      <ul>
        <li>가격 예측·판매 추천·날씨·사건 알림·과거 사례는 공공 데이터로 계산한 <strong>참고 정보</strong>입니다. 실제 가격과 다를 수 있습니다.</li>
        <li>채팅·증상 진단 답변은 AI가 공공 자료를 근거로 만든 것으로, 틀릴 수 있습니다. 중요한 판단은 출처 원문이나 가까운 농업기술센터에 확인해 주세요.</li>
        <li>판매 시기·시장 선택 등 결정과 그 결과의 책임은 이용자에게 있습니다.</li>
      </ul>

      <h3>4. 이용 제한</h3>
      <ul>
        <li>채팅·증상 진단은 회원마다 하루 20회까지 질문할 수 있습니다.</li>
        <li>다른 사람의 계정을 쓰거나, 자동화된 방법으로 서비스에 과도한 요청을 보내면 이용을 제한할 수 있습니다.</li>
      </ul>

      <h3>5. 데이터 출처</h3>
      <p>
        서비스에 쓰는 데이터의 출처와 이용 조건은
        <RouterLink :to="{ name: 'policies', params: { tab: 'sources' } }">데이터 출처</RouterLink>에서 볼 수 있습니다.
      </p>
    </article>

    <!-- 개인정보처리방침 (REQ-NFR-006) -->
    <article v-else-if="tab === 'privacy'" class="card">
      <h2>개인정보처리방침</h2>
      <p class="muted">시행일 {{ PRIVACY_DATE }}</p>

      <h3>1. 모으는 정보</h3>
      <table class="kv">
        <tbody>
          <tr>
            <th scope="row">가입할 때 (필수)</th>
            <td>아이디, 이메일(아이디·비밀번호 찾기에만 사용), 비밀번호(암호화해서 저장), 위치(시·군까지만)</td>
          </tr>
          <tr>
            <th scope="row">가입할 때 (선택)</th>
            <td>관심 품목</td>
          </tr>
          <tr>
            <th scope="row">이용하면서 직접 입력</th>
            <td>관심 시장, 판매 기록(날짜·시장·품목·등급·물량·받은 금액), 운송비·보관비·감모율, 내 농사(품목·단계·물량), 채팅·증상 진단 질문, 커뮤니티 글과 댓글</td>
          </tr>
          <tr>
            <th scope="row">이용하면서 만들어지는 정보</th>
            <td>농사 일지(할 일을 끝내거나 건너뛴 기록), 오늘 할 일과 주간 계획, 채팅·증상 진단 답변과 이용 기록, 알림</td>
          </tr>
        </tbody>
      </table>
      <p>이름·전화번호·자세한 주소는 받지 않습니다.</p>

      <h3>2. 쓰는 곳</h3>
      <ul>
        <li>위치: 판매 추천의 시장까지 거리 계산, 우리 지역 기상특보 알림</li>
        <li>관심 품목: 대시보드 가격, 품목 관련 알림</li>
        <li>관심 시장: 시장을 고를 때 목록 맨 위에 보여 주기</li>
        <li>판매 기록·비용 값: 시장 평균 대비 내가 받은 가격, 판매 추천의 예상 수령액 계산</li>
        <li>내 농사·농사 일지: 오늘 할 일과 주간 계획 만들기, 채팅 답변, 판매 추천의 물량 계산</li>
        <li>채팅 기록: 이전 대화 다시 보기, 하루 질문 횟수 확인</li>
        <li>커뮤니티 글·댓글: 게시판에 보여 주기 (다른 이용자도 봅니다)</li>
      </ul>

      <h3>3. 보관과 삭제</h3>
      <p>
        회원이 탈퇴하면 위 정보(프로필·관심 품목·관심 시장·판매 기록·내 농사와 농사 일지·할 일과 계획·채팅 기록·커뮤니티 글과 댓글·알림)를 <strong>바로 모두 삭제</strong>합니다.
        탈퇴 전에도 판매 기록, 내 농사(농사 일지·할 일·계획도 함께 삭제), 채팅 대화, 커뮤니티 글과 댓글은 직접 지울 수 있습니다.
      </p>
      <p>채팅 대화(증상 진단·할 일 설명 기록 포함)를 지우면 다음과 같이 처리합니다.</p>
      <ul>
        <li>바로 삭제: 대화 제목, 질문과 답변 글, 출처 목록, 이 브라우저에 둔 그 대화의 사진 사본</li>
        <li>
          탈퇴할 때까지 보관: 글을 뺀 이용 기록(질문·답변 구분, 상담 유형, 질문·답변·삭제 시각, AI 사용량, 응답 시간).
          하루 질문 횟수를 세고 AI 비용과 응답 속도를 확인하는 데 씁니다.
        </li>
        <li>
          최대 24시간 보관: 같은 질문에 빨리 답하려고 서버에 잠시 저장한 일부 답변과 출처, 할 일 설명.
          대화를 지우거나 탈퇴해도 이 시간이 지나야 없어집니다. 저장한 답변에는 누가 물었는지와 질문 글을 함께 두지 않으며, 같은 질문을 한 다른 회원에게도 보일 수 있습니다.
        </li>
      </ul>
      <p>
        올린 사진은 서버에 저장하지 않습니다. 대화를 다시 열 때 보여 줄 작은 사본과 마지막 증상 진단 1건(사진·증상·결과)은 이 브라우저에만 두고,
        로그아웃하거나 탈퇴하면 지웁니다. 마지막 증상 진단은 대화를 지워도 남습니다.
      </p>

      <h3>4. 외부로 보내는 정보</h3>
      <p>
        채팅·증상 진단 답변과 내 농사의 오늘 할 일·주간 계획·할 일 설명을 만들기 위해 아래 정보를 AI 서비스 제공사(Anthropic, 미국)로 보냅니다.
        SSAFY의 AI 중계 서버를 거쳐 보낼 수 있습니다.
      </p>
      <ul>
        <li>채팅·증상 진단에 입력한 질문과 올린 사진, 같은 대화의 최근 질문과 답변</li>
        <li>위치(시·군까지만): 날씨·알림을 묻는 채팅, 오늘 할 일과 주간 계획을 만들 때</li>
        <li>내 농사의 품목·단계·물량, 최근 농사 일지, 오늘 할 일과 주간 계획의 일부, 받은 알림</li>
        <li>판매 추천 계산 결과(물량, 예상 수령액, 운송비 등)</li>
      </ul>
      <p>
        아이디·이메일·비밀번호·판매 기록은 AI로 보내지 않습니다. 질문과 사진에 이름·전화번호 같은 개인정보를 넣지 말아 주세요.
      </p>
      <p>
        시장까지 거리와 날씨를 알아볼 때는 회원을 알 수 있는 정보 없이 시·군의 대표 위치만 카카오모빌리티와 기상청에 보냅니다.
        인증 메일을 보낼 때는 이메일 주소를 메일 발송 서비스에 전달합니다. 그 밖에는 개인정보를 다른 곳에 제공하지 않습니다.
      </p>

      <h3>5. 이용자의 권리</h3>
      <p>
        <RouterLink :to="{ name: 'mypage' }">내 정보</RouterLink> 화면에서 위치·관심 품목·비용 값을 보고 고치거나 탈퇴할 수 있습니다.
      </p>
    </article>

    <!-- 데이터 출처 (REQ-NFR-007) -->
    <article v-else class="card">
      <h2>데이터 출처</h2>
      <p>
        팜잇은 아래 공공 데이터를 받아 가공해서 보여 줍니다. 각 화면과 채팅 답변에도 출처를 함께 표시합니다.
        공공누리 제3·4유형 자료는 내용을 싣지 않고 원문 링크만 제공하며, 상업적 이용이 금지된 자료는 쓰지 않습니다.
      </p>

      <section v-for="g in DATA_SOURCES" :key="g.group" class="group">
        <h3>{{ g.group }}</h3>
        <ul class="sources">
          <li v-for="s in g.items" :key="s.name">
            <p class="name">{{ s.name }}</p>
            <dl>
              <dt>제공</dt>
              <dd>
                <a v-if="s.url" :href="s.url" target="_blank" rel="noopener noreferrer">{{ s.provider }} ↗</a>
                <template v-else>{{ s.provider }}</template>
              </dd>
              <dt>쓰는 곳</dt>
              <dd>{{ s.use }}</dd>
              <dt>이용 조건</dt>
              <dd>{{ s.terms }}</dd>
            </dl>
          </li>
        </ul>
      </section>

      <p class="muted">채팅·증상 진단 답변은 Anthropic의 Claude 모델로 만듭니다.</p>
    </article>
  </section>
</template>

<style scoped>
.policy-view {
  max-width: 800px;
  margin: 0 auto;
}
h2 {
  font-size: var(--font-size-lg);
  font-weight: 700;
}
h3 {
  font-size: var(--font-size-md);
  font-weight: 700;
  margin: var(--space-4) 0 var(--space-2);
}
p,
li {
  line-height: 1.6;
}
ul {
  padding-left: var(--space-5);
}
.muted {
  font-size: var(--font-size-sm);
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  border-bottom: 1px solid var(--color-border);
  margin-bottom: var(--space-4);
}
.tabs a {
  padding: var(--space-3) var(--space-3);
  border-bottom: 3px solid transparent;
  color: var(--color-text-muted);
  text-decoration: none;
}
.tabs a.active {
  border-bottom-color: var(--color-primary);
  color: var(--color-heading);
  font-weight: 700;
}
.tabs a:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.kv {
  width: 100%;
  border-collapse: collapse;
}
.kv th,
.kv td {
  padding: var(--space-2);
  border-bottom: 1px solid var(--color-border);
  text-align: left;
  vertical-align: top;
}
.kv th {
  width: 9em;
  font-weight: 700;
}
.sources {
  list-style: none;
  padding: 0;
  display: grid;
  gap: var(--space-2);
}
.sources li {
  padding: var(--space-3);
  border-radius: var(--radius);
  background: var(--color-background-soft);
}
.name {
  font-weight: 700;
  margin-bottom: var(--space-1);
}
dl {
  display: grid;
  grid-template-columns: 5em 1fr;
  gap: 2px var(--space-2);
  font-size: var(--font-size-sm);
}
dt {
  color: var(--color-text-muted);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
a {
  color: var(--color-primary);
}
/* 좁은 화면: 표의 머리 칸을 위로 올려 한 줄씩 쌓는다 (375px) */
@media (max-width: 480px) {
  .kv th,
  .kv td {
    display: block;
    width: auto;
  }
  .kv th {
    padding-bottom: 0;
    border-bottom: 0;
  }
}
</style>

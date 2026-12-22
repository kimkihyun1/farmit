<script setup>
import { computed, onMounted, ref } from 'vue'
import { fetchMembers, setMemberActive } from '@/api/ops'
import BaseButton from '@/components/common/BaseButton.vue'
import BaseInput from '@/components/common/BaseInput.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import OpsTabs from '@/components/ops/OpsTabs.vue'
import { useStaffOnly } from '@/components/ops/useStaffOnly'
import { useToastStore } from '@/stores/toast'
import { pageCount } from '@/utils/community'

// SCR-024 회원 관리 (REQ-OPS-003·004, docs/api.md 2.13). 관리자 전용.
// 관리자 계정에는 정지 버튼을 보이지 않지만, 실제로 막는 것은 API다(409).
const SIZE = 20
const LOAD_FAILED = '회원 목록을 불러오지 못했습니다.'
const FILTERS = [
  { value: 'all', label: '전체' },
  { value: 'active', label: '이용 중' },
  { value: 'suspended', label: '정지' },
]
const toast = useToastStore()
const rows = ref(null)
const meta = ref(null)
const loading = ref(false)
const errorMessage = ref('')
const savingId = ref(null) // 정지·해제를 보내는 중인 회원

const input = ref('') // 입력 중인 검색어. 찾기를 눌러야 조건이 된다
// 화면에 보이는 목록의 조건. 목록과 함께만 바꾼다 → 조회가 실패해도 표시된 조건과 회원이 어긋나지 않는다
const shown = ref({ q: '', status: 'all', page: 1 })
let wanted = shown.value // 마지막으로 요청한 조건. 실패하면 shown으로 되돌린다
const pages = computed(() => (meta.value ? pageCount(meta.value.total, SIZE) : 1))

const { track, handleDenied } = useStaffOnly(() => {
  rows.value = null
  meta.value = null
})

let seq = 0 // 조건을 빠르게 바꿔도 마지막 요청 결과만 쓴다
async function load() {
  const mySeq = ++seq
  const isCurrent = track()
  const query = wanted
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await fetchMembers({ ...query, size: SIZE })
    if (mySeq !== seq || !isCurrent()) return
    // 마지막 쪽의 하나 남은 회원이 조건에서 빠지면(정지 목록에서 해제) 있는 쪽으로 돌아간다
    const last = pageCount(res.meta.total, SIZE)
    if (query.page > last) return await go({ page: last })
    rows.value = res.data
    meta.value = res.meta
    shown.value = query
  } catch (e) {
    if (!isCurrent()) return
    if (await stopIfDenied(e, isCurrent)) return // 권한 거절은 이전 조회의 응답이어도 지금 화면의 일이다. 순서보다 먼저 본다
    if (mySeq !== seq) return
    wanted = shown.value
    errorMessage.value = e.apiError?.status < 500 && e.apiError?.message ? e.apiError.message : LOAD_FAILED
  } finally {
    if (mySeq === seq) loading.value = false
  }
}

/** 401·403이면 회원 정보를 지우고 뒤처리까지 한 뒤 true. 목록 조회와 정지가 함께 쓴다 */
async function stopIfDenied(e, isCurrent) {
  const { status, code, message } = e.apiError ?? {}
  if (status !== 401 && code !== 'FORBIDDEN') return false
  const mySeq = ++seq // 권한이 있을 때 보낸 조회가 늦게 성공해도 지운 목록을 다시 채우지 않는다
  wanted = shown.value
  loading.value = true
  const moved = await handleDenied(e, isCurrent)
  if (mySeq === seq) {
    loading.value = false
    if (!moved) errorMessage.value = message || LOAD_FAILED
  }
  return true
}

function go(next) {
  wanted = { ...wanted, page: 1, ...next } // 조건을 바꾸면 첫 쪽부터
  return load()
}

async function toggle(member) {
  const message = member.is_active
    ? `${member.username} 회원의 이용을 정지할까요? 로그인해 있어도 바로 막힙니다. 글과 기록은 지워지지 않습니다.`
    : `${member.username} 회원의 이용 정지를 풀까요?`
  if (!window.confirm(message)) return
  const isCurrent = track()
  savingId.value = member.id
  try {
    await setMemberActive(member.id, !member.is_active)
    if (!isCurrent()) return // 서버에서는 처리됐지만, 떠난 화면의 결과를 지금 화면에 띄우지 않는다
    toast.show(`${member.username} 회원${member.is_active ? '의 이용을 정지했습니다.' : '의 이용 정지를 풀었습니다.'}`)
  } catch (e) {
    if (!isCurrent() || (await stopIfDenied(e, isCurrent))) return
    const { status: http, message: text } = e.apiError ?? {}
    if (http >= 400 && http < 500 && http !== 429) toast.show(text) // 429·5xx·네트워크는 인터셉터가 띄운다
  } finally {
    savingId.value = null
  }
  await load() // 요약 숫자와 목록을 서버 값으로 맞춘다. 실패했어도 그 사이 바뀐 상태(탈퇴·관리자 지정)를 보여 준다
}

const day = (iso) => iso.slice(0, 10) // API가 한국 시각으로 준다
const minute = (iso) => iso.slice(0, 16).replace('T', ' ')

onMounted(load)
</script>

<template>
  <section class="members">
    <OpsTabs />
    <header class="page-head">
      <h1 class="page-title">회원 관리</h1>
      <BaseButton :loading="loading" @click="load">새로고침</BaseButton>
    </header>

    <dl v-if="meta" class="summary">
      <div class="card">
        <dt class="stat-label">전체 회원</dt>
        <dd class="stat-value">{{ meta.summary.total.toLocaleString() }}<span class="stat-unit">명</span></dd>
      </div>
      <div class="card">
        <dt class="stat-label">최근 {{ meta.new_days }}일 가입</dt>
        <dd class="stat-value">{{ meta.summary.new.toLocaleString() }}<span class="stat-unit">명</span></dd>
      </div>
      <div class="card">
        <dt class="stat-label">이용 정지</dt>
        <dd class="stat-value">{{ meta.summary.suspended.toLocaleString() }}<span class="stat-unit">명</span></dd>
      </div>
    </dl>

    <form class="search" role="search" @submit.prevent="go({ q: input })">
      <BaseInput v-model.trim="input" label="아이디로 찾기" type="search" maxlength="20" autocomplete="off" />
      <BaseButton type="submit">찾기</BaseButton>
    </form>
    <div class="filters" role="group" aria-label="회원 상태">
      <button
        v-for="f in FILTERS"
        :key="f.value"
        type="button"
        :class="{ active: shown.status === f.value }"
        :aria-pressed="shown.status === f.value"
        @click="go({ status: f.value })"
      >
        {{ f.label }}
      </button>
    </div>

    <p v-if="errorMessage" class="callout callout--danger" role="alert">{{ errorMessage }}</p>
    <LoadingSpinner v-if="loading && !rows" label="회원 목록을 불러오는 중…" />

    <section v-if="rows" class="card">
      <header class="card-head">
        <h2 class="card-title">회원 목록</h2>
        <span class="muted total">{{ shown.q ? `'${shown.q}' 검색 결과 ` : '' }}{{ meta.total.toLocaleString() }}명</span>
      </header>
      <EmptyState v-if="!rows.length" title="조건에 맞는 회원이 없습니다" />
      <ul v-else class="rows">
        <li v-for="m in rows" :key="m.id" class="row">
          <div class="info">
            <span class="name">
              {{ m.username }}
              <span v-if="m.is_admin" class="badge badge--primary">관리자</span>
              <span v-if="!m.is_active" class="badge badge--danger">이용 정지</span>
            </span>
            <span class="meta">
              <span>{{ m.sido ? `${m.sido} ${m.sigungu}` : '지역 없음' }}</span>
              <span>{{ m.email || '이메일 없음' }}</span>
              <span>가입 {{ day(m.date_joined) }}</span>
              <span>마지막 로그인 {{ m.last_login ? minute(m.last_login) : '없음' }}</span>
            </span>
          </div>
          <BaseButton
            v-if="!m.is_admin"
            :loading="savingId === m.id"
            :disabled="savingId !== null || loading"
            :aria-label="`${m.username} ${m.is_active ? '이용 정지' : '정지 해제'}`"
            @click="toggle(m)"
          >
            {{ m.is_active ? '이용 정지' : '정지 해제' }}
          </BaseButton>
        </li>
      </ul>
      <nav v-if="pages > 1" class="pager" aria-label="쪽 이동">
        <BaseButton :disabled="shown.page <= 1 || loading" @click="go({ page: shown.page - 1 })">이전</BaseButton>
        <span>{{ shown.page }} / {{ pages }}</span>
        <BaseButton :disabled="shown.page >= pages || loading" @click="go({ page: shown.page + 1 })">다음</BaseButton>
      </nav>
    </section>
  </section>
</template>

<style scoped>
.members {
  display: grid;
  gap: var(--space-3);
}
.summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  margin: 0;
}
.summary dd {
  margin: 0;
}
.search {
  display: flex;
  align-items: flex-end;
  gap: var(--space-2);
}
.search :deep(.field) {
  flex: 1;
  min-width: 0;
  max-width: 320px;
}
.filters {
  display: flex;
  gap: var(--space-2);
}
.filters button {
  min-height: 36px;
  padding: var(--space-1) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background);
  color: var(--color-text-muted);
  font-size: var(--font-size-sm);
  font-weight: 700;
  cursor: pointer;
}
.filters button.active {
  border-color: var(--color-heading);
  color: var(--color-heading);
}
.filters button:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.total {
  font-size: var(--font-size-sm);
}
.rows {
  list-style: none;
  padding: 0;
}
.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) 0;
}
.row + .row {
  border-top: 1px solid var(--color-border);
}
.row :deep(.base-button) {
  flex: none;
}
.info {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
  overflow-wrap: anywhere; /* 긴 아이디·이메일이 버튼 밑으로 들어가지 않게 줄을 바꾼다 */
}
.name {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-heading);
  font-weight: 500;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--color-border);
}
@media (max-width: 479px) {
  .summary {
    gap: var(--space-2);
  }
  .summary .card {
    padding: var(--space-3);
  }
}
</style>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { fetchCollectStatus } from '@/api/ops'
import BaseButton from '@/components/common/BaseButton.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingSpinner from '@/components/common/LoadingSpinner.vue'
import OpsTabs from '@/components/ops/OpsTabs.vue'
import { useStaffOnly } from '@/components/ops/useStaffOnly'
import { formatKstDateTime } from '@/utils/dates'
import { isUsageHigh, runStatus, usagePercent } from '@/utils/ops'

// SCR-023 운영 현황 (REQ-OPS-001, docs/api.md 2.13). 관리자 전용이고 보기만 한다.
// 라우터 가드가 일반 회원을 막지만, 실제 권한은 API가 확인한다(403).
const data = ref(null)
const meta = ref(null)
const loading = ref(false)
const errorMessage = ref('')
const problems = computed(() => data.value.sources.filter((s) => s.status !== 'success').length)

const { track, handleDenied } = useStaffOnly(() => {
  data.value = null
  meta.value = null
})

async function load() {
  loading.value = true
  errorMessage.value = ''
  const isCurrent = track()
  try {
    const res = await fetchCollectStatus()
    if (!isCurrent()) return
    data.value = res.data
    meta.value = res.meta
  } catch (e) {
    if (!isCurrent() || (await handleDenied(e, isCurrent))) return
    // 네트워크 오류·5xx면 앞서 받은 값은 남기고 안내만 띄운다 (기준 시각이 같이 보인다)
    errorMessage.value =
      e.apiError?.status < 500 && e.apiError?.message ? e.apiError.message : '운영 현황을 불러오지 못했습니다.'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="ops">
    <OpsTabs />
    <header class="page-head">
      <div>
        <h1 class="page-title">운영 현황</h1>
        <p v-if="meta" class="muted as-of">{{ formatKstDateTime(meta.as_of) }} 기준</p>
      </div>
      <BaseButton :loading="loading" @click="load">새로고침</BaseButton>
    </header>

    <p v-if="errorMessage" class="callout callout--danger" role="alert">{{ errorMessage }}</p>
    <LoadingSpinner v-if="loading && !data" label="운영 현황을 불러오는 중…" />

    <template v-if="data">
      <div class="usage">
        <div v-for="u in data.usage" :key="u.label" class="card">
          <p class="stat-label">{{ u.label }} · 오늘 API 호출</p>
          <p class="stat-value">
            {{ u.used.toLocaleString() }}<span class="stat-unit">/ {{ u.limit.toLocaleString() }}건</span>
          </p>
          <div class="bar" aria-hidden="true">
            <div :class="{ high: isUsageHigh(u.used, u.limit) }" :style="{ width: `${usagePercent(u.used, u.limit)}%` }"></div>
          </div>
          <p class="stat-meta">하루 한도의 {{ usagePercent(u.used, u.limit) }}%</p>
        </div>
      </div>

      <section class="card">
        <header class="card-head">
          <h2 class="card-title">출처별 마지막 수집</h2>
          <span v-if="problems" class="badge badge--danger">확인 필요 {{ problems }}곳</span>
        </header>
        <EmptyState v-if="!data.sources.length" title="수집 기록이 없습니다" />
        <ul v-else class="rows">
          <li v-for="s in data.sources" :key="s.source" class="row">
            <span class="name">
              <span :class="runStatus(s.status).badge">{{ runStatus(s.status).label }}</span>
              {{ s.label }}
            </span>
            <span class="meta">
              <span>{{ formatKstDateTime(s.finished_at ?? s.started_at) }}</span>
              <span>저장 {{ s.row_count.toLocaleString() }}건</span>
              <span>오늘 호출 {{ s.calls_today.toLocaleString() }}건</span>
              <span v-if="s.status !== 'success'" class="last-success">
                마지막 성공 {{ s.last_success_at ? formatKstDateTime(s.last_success_at) : '없음' }}
              </span>
            </span>
          </li>
        </ul>
      </section>

      <section class="card">
        <header class="card-head">
          <h2 class="card-title">최근 {{ meta.failure_days }}일 수집 실패</h2>
          <span class="muted total">
            {{ meta.failure_total }}건<template v-if="meta.failure_total > data.failures.length">
              중 최신 {{ data.failures.length }}건</template>
          </span>
        </header>
        <EmptyState v-if="!data.failures.length" title="실패한 수집이 없습니다" />
        <ul v-else class="rows">
          <li v-for="f in data.failures" :key="f.id" class="row">
            <span class="name">
              <span :class="runStatus(f.status).badge">{{ runStatus(f.status).label }}</span>
              {{ f.label }}
            </span>
            <span class="meta">
              <span>{{ formatKstDateTime(f.finished_at ?? f.started_at) }}</span>
              <span>대상 날짜 {{ f.target_date }}</span>
            </span>
            <p class="reason">{{ f.error_msg || '사유가 기록되지 않았습니다.' }}</p>
          </li>
        </ul>
      </section>
    </template>
  </section>
</template>

<style scoped>
.ops {
  display: grid;
  gap: var(--space-3);
}
.page-head {
  margin-bottom: var(--space-2);
}
.as-of,
.total {
  font-size: var(--font-size-sm);
}
.usage {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: var(--space-3);
}
.bar {
  height: 8px;
  margin: var(--space-2) 0;
  overflow: hidden;
  border-radius: var(--radius-sm);
  background: var(--color-background-mute);
}
.bar div {
  height: 100%;
  background: var(--color-primary);
}
.bar .high {
  background: var(--color-danger);
}
.rows {
  list-style: none;
  padding: 0;
}
.row {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-3) 0;
}
.row + .row {
  border-top: 1px solid var(--color-border);
}
.name {
  display: flex;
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
.last-success {
  color: var(--color-danger);
}
.reason {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius);
  background: var(--color-background-soft);
  font-size: var(--font-size-sm);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>

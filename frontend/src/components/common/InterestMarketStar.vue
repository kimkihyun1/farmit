<script setup>
import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { isInterestMarket } from '@/utils/profile'

// 관심 시장 표시 ★ (내 정보·시장 선택 상자의 ★와 같은 값, auth.user.interest_markets).
// 시장 이름 뒤에 둔다. 관심 시장이 아니거나 비회원이면 아무것도 그리지 않는다.
// 예: {{ r.market_name }}<InterestMarketStar :market-id="r.market_id" />
const props = defineProps({ marketId: { type: String, required: true } })
const auth = useAuthStore()
const on = computed(() => isInterestMarket(auth.user, props.marketId)) // 저장하면 auth.user가 바뀌어 바로 다시 그린다
</script>

<template>
  <span v-if="on" class="star" title="관심 시장">★<span class="sr-only">관심 시장</span></span>
</template>

<style scoped>
.star {
  margin-left: var(--space-1);
  color: var(--color-primary);
}
</style>

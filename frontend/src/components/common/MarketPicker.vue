<script setup>
import { computed, onMounted, ref } from 'vue'
import http from '@/api/http'
import { filterMarkets } from '@/utils/profile'

// 관심 시장 고르기 (GET /api/markets, docs/api.md 2.2). 내 정보(SCR-015)에서 쓴다.
// 시장은 32곳뿐이라 처음 한 번 다 받아 두고 이름·시도 일부로 거른다 (ItemPicker는 품목이 많아 서버 검색).
// v-model = 고른 시장 [{ market_id, name }]. 서버에는 부모가 market_id 목록(interest_market_ids)으로 보낸다.
// 관심 시장은 시장 선택 상자 맨 위와 홈의 오늘 경매가 대표 시장에 쓰인다 (screens.md 1절).
const selected = defineModel({ type: Array, required: true })
const props = defineProps({
  max: { type: Number, default: 5 }, // 관심 시장 최대 개수 (api.md)
  error: { type: String, default: '' },
})

const query = ref('')
const markets = ref([])
const failed = ref(false)

onMounted(async () => {
  try {
    markets.value = (await http.get('/markets')).data.data
  } catch {
    failed.value = true // 5xx·네트워크 오류 토스트는 인터셉터가 띄운다
  }
})

const results = computed(() => filterMarkets(markets.value, query.value))
const selectable = computed(() => results.value.filter((m) => !selected.value.some((s) => s.market_id === m.market_id)))

function add(market) {
  if (selected.value.length >= props.max) return
  selected.value = [...selected.value, { market_id: market.market_id, name: market.name }]
  query.value = ''
}

function remove(id) {
  selected.value = selected.value.filter((s) => s.market_id !== id)
}
</script>

<template>
  <fieldset class="market-picker">
    <legend>관심 시장 (선택, 최대 {{ max }}개)</legend>
    <ul v-if="selected.length" class="chips">
      <li v-for="s in selected" :key="s.market_id">
        {{ s.name }}
        <button type="button" :aria-label="`${s.name} 빼기`" @click="remove(s.market_id)">×</button>
      </li>
    </ul>
    <input
      v-model="query"
      type="search"
      class="search"
      placeholder="시장 이름이나 시도 검색 (예: 가락, 경상)"
      aria-label="관심 시장 검색"
      :disabled="selected.length >= max || failed"
    />
    <ul v-if="query.trim() && selectable.length" class="results">
      <li v-for="m in selectable" :key="m.market_id">
        <button type="button" @click="add(m)">
          {{ m.name }} <span class="category">{{ m.sido }}</span>
        </button>
      </li>
    </ul>
    <p v-else-if="query.trim() && !results.length" class="msg">검색 결과가 없습니다.</p>
    <p v-if="failed" class="msg error">시장 목록을 불러오지 못했습니다.</p>
    <p v-else class="msg">가격 통계·판매 추천의 시장 목록 맨 위에 보이고, 홈의 오늘 경매가에서 먼저 보여 줍니다.</p>
    <p v-if="error" class="msg error">{{ error }}</p>
  </fieldset>
</template>

<style scoped>
fieldset {
  border: 0;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
legend {
  font-size: var(--font-size-sm);
  font-weight: 700;
  color: var(--color-heading);
  margin-bottom: var(--space-1);
}
.search {
  min-width: 0;
  min-height: 40px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--color-border-hover);
  border-radius: var(--radius);
  background: var(--color-background-soft);
  color: var(--color-text);
  font: inherit;
}
.search:focus {
  outline: none;
  border-color: var(--color-heading);
  box-shadow: var(--focus-ring);
}
.msg {
  font-size: var(--font-size-sm);
  color: var(--color-text-muted);
}
.msg.error {
  color: var(--color-danger);
}
.chips {
  list-style: none;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.chips li {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 2px var(--space-1) 2px var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--color-background-mute);
}
.chips button {
  border: 0;
  background: none;
  color: var(--color-text-muted);
  font-size: var(--font-size-md);
  line-height: 1;
  padding: var(--space-1) var(--space-2);
  cursor: pointer;
}
.results {
  list-style: none;
  padding: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  max-height: 200px;
  overflow-y: auto;
}
.results button {
  width: 100%;
  text-align: left;
  padding: var(--space-2) var(--space-3);
  border: 0;
  background: none;
  color: var(--color-text);
  font: inherit;
  cursor: pointer;
}
.results button:hover,
.results button:focus-visible {
  background: var(--color-background-mute);
  outline: none;
}
.category {
  color: var(--color-text-muted);
  font-size: var(--font-size-sm);
}
</style>

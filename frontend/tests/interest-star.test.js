import { createPinia, setActivePinia } from 'pinia'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { beforeEach, describe, expect, it } from 'vitest'
import InterestMarketStar from '@/components/common/InterestMarketStar.vue'
import { useAuthStore } from '@/stores/auth'
import compareSrc from '@/components/price/PriceCompareTable.vue?raw'
import realtimeSrc from '@/components/price/PriceRealtimeCard.vue?raw'

// 관심 시장 ★ (Codex 3차 리뷰 P3-5). 새 테스트 도구 없이 Vue에 들어 있는 서버 렌더러로 실제 부품을 그려 본다.
// 두 표는 데이터를 화면에서 불러와 그대로 그리기 어려워, 같은 ★ 부품을 시장 이름 뒤에 쓰는지만 소스로 확인한다.

let pinia
beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
})

async function render(marketId) {
  const app = createSSRApp({ render: () => h(InterestMarketStar, { marketId }) })
  app.use(pinia)
  return renderToString(app)
}

describe('관심 시장 ★ 그리기', () => {
  it('비회원에게는 그리지 않는다', async () => {
    expect(await render('110001')).not.toContain('★')
  })

  it('관심 시장이 없는 회원에게도 그리지 않는다', async () => {
    useAuthStore().user = { username: 'u', interest_markets: [] }
    expect(await render('110001')).not.toContain('★')
  })

  it('관심 시장을 저장하면(auth.user가 바뀌면) 그리고, 빼면 지운다', async () => {
    const auth = useAuthStore()
    auth.user = { username: 'u', interest_markets: [{ market_id: '110001', name: '서울가락' }] }
    expect(await render('110001')).toContain('★')
    expect(await render('250001')).not.toContain('★')
    auth.user = { ...auth.user, interest_markets: [] }
    expect(await render('110001')).not.toContain('★')
  })

  it('시장 비교 표와 당일 경매가 표가 시장 이름 뒤에 같은 ★ 부품을 쓴다', () => {
    for (const src of [compareSrc, realtimeSrc]) {
      expect(src).toContain('{{ r.market_name }}<InterestMarketStar :market-id="r.market_id" />')
    }
  })
})

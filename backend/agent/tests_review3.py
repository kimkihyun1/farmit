"""Codex 3차 리뷰 B(2026-12-21) 회귀 테스트. TODAY = 2026-12-11(금, 12월 중순).
표시 제목·출처 식별(ref)·유효 기간(valid_until)을 나눈 뒤의 중복·이월 규칙을 본다."""
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.test import Client
from django.utils import timezone

from alerts.models import Alert, SpecialEvent
from codes.models import Item, Market
from farming.models import FarmSchedule
from prices.models import Forecast, SettlePrice
from rag import llm

from . import brief, farmlog, tools
from .models import DailyBrief, DailyTodo, FarmLog, MyFarm, PlanItem
from .tests_brief import TODAY, Base

UTC = dt_timezone.utc
LLM_DOWN = llm.LlmError('unavailable', 'x')


def down(farm, day, trigger='DAILY'):
    with mock.patch('rag.llm.run_tools', side_effect=LLM_DOWN):
        return brief.generate(farm, day, trigger)


def handle(todo, state):
    farmlog.set_state(todo, state, timezone.now(), todo.brief.brief_date)


class AlertBase(Base):
    def warn(self, ref, when):
        e = SpecialEvent.objects.create(event_type='WARNING', sido='경상북도', sigungu='안동시', occurred_at=when,
                                        title='안동시 한파주의보 발표', source_url='', source_ref=ref)
        Alert.objects.create(user=self.user, special_event=e)
        return e

    def alerts(self, b):
        return [t for t in b.todos.all() if t.ref.startswith('alert:')]


# ── 1. 같은 시간대의 다른 특보 ──────────────────────────────────


class SameHourAlertTest(AlertBase):
    def check(self, state):
        a = self.warn('20261211141000:경북:한파주의보:발표', datetime(2026, 12, 11, 5, 10, tzinfo=UTC))   # 한국 14:10
        first = down(self.farm, TODAY)
        [ta] = self.alerts(first)
        handle(ta, state)
        b = self.warn('20261211145000:경북:한파주의보:발표', datetime(2026, 12, 11, 5, 50, tzinfo=UTC))   # 한국 14:50
        again = down(self.farm, TODAY, 'WARNING')
        rows = [(t.ref, t.state) for t in self.alerts(again)]
        self.assertEqual(rows, [(f'alert:{a.id}', state), (f'alert:{b.id}', 'OPEN')])
        self.assertNotEqual(*[t.title for t in self.alerts(again)])          # 표시 제목도 분 단위로 구분된다

    def test_14시10분_특보를_끝내도_14시50분_특보가_나온다(self):
        self.check('DONE')

    def test_건너뛰어도_나온다(self):
        self.check('SKIPPED')

    def test_같은_특보를_다시_읽어도_한_번만(self):
        self.warn('r1', datetime(2026, 12, 11, 5, 10, tzinfo=UTC))
        down(self.farm, TODAY)
        b = down(self.farm, TODAY, 'WARNING')
        self.assertEqual(len(self.alerts(b)), 1)

    def test_다음_날_같은_제목의_새_특보와_자정_경계(self):
        a = self.warn('r1', datetime(2026, 12, 11, 14, 59, tzinfo=UTC))    # 한국 12/11 23:59
        handle(self.alerts(down(self.farm, TODAY))[0], 'DONE')
        b = self.warn('r2', datetime(2026, 12, 11, 15, 0, tzinfo=UTC))     # 한국 12/12 00:00
        nxt = down(self.farm, TODAY + timedelta(days=1))
        [t] = self.alerts(nxt)
        self.assertEqual((t.ref, t.carry_count, t.valid_until), (f'alert:{b.id}', 0, date(2026, 12, 18)))
        self.assertIn('12월 12일 00:00', t.title)
        self.assertNotEqual(a.id, b.id)


# ── 2. 같은 자료의 미완료 할 일은 새로 만들지 않고 넘긴다 ──────────────────────────


class SameSourceCarryTest(AlertBase):
    def chain(self, days=3):
        """LLM이 며칠 내리 실패할 때 특보·판매 추천 할 일의 (넘어온 횟수, 물을 것)"""
        out = []
        for n in range(days):
            b = down(self.farm, TODAY + timedelta(days=n))
            out.append([(t.ref.split(':')[0], t.carry_count, farmlog.prompt(t)) for t in b.todos.select_related('carried_from')
                        if t.ref.startswith(('alert:', 'sale:'))])
        return out

    def sale(self):
        return [{'title': '사과 판매 추천 계산 (12월 7일 주 예측 기준)', 'source_label': 'l', 'url': '',
                 'source_type': 'recommendation', 'text': 't', 'basis': '12월 7일 주 예측 기준',
                 'ref': f'sale:{self.apple.item_id}:2026-12-07', 'valid_until': date(2026, 12, 27)}]

    def test_같은_특보와_판매_추천이_3일_내리_넘어온다(self):
        self.warn('r1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        with mock.patch('agent.tools.sale_recommendation', return_value=self.sale()):
            got = self.chain()
        self.assertEqual(got, [[('alert', 0, None), ('sale', 0, None)],
                               [('alert', 1, 'ASK_DONE'), ('sale', 1, 'ASK_DONE')],
                               [('alert', 2, 'CONFIRM'), ('sale', 2, 'CONFIRM')]])

    def test_미룬_일은_넘어가고_건너뛴_일과_끝낸_일은_다시_만들지_않는다(self):
        self.warn('r1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        with mock.patch('agent.tools.sale_recommendation', return_value=self.sale()):
            first = down(self.farm, TODAY)
            [alert] = self.alerts(first)
            sale = first.todos.get(ref__startswith='sale:')
            handle(alert, 'POSTPONED')
            handle(sale, 'SKIPPED')
            nxt = down(self.farm, TODAY + timedelta(days=1))
            self.assertEqual([(t.ref.split(':')[0], t.carry_count) for t in nxt.todos.all() if t.ref[:5] in ('alert', 'sale:')],
                             [('alert', 1)])
            handle(nxt.todos.get(ref__startswith='alert:'), 'DONE')
            third = down(self.farm, TODAY + timedelta(days=2))
        self.assertFalse(third.todos.filter(ref__startswith='alert:').exists())

    def test_세_번_넘어와_멈춘_일을_새_할_일로_다시_만들지_않는다(self):
        self.warn('r1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        counts = [next((n for kind, n, _ in day if kind == 'alert'), None) for day in self.chain(5)]
        self.assertEqual(counts, [0, 1, 2, 3, None])     # 3번 넘어온 뒤로는 넘기지도 새로 만들지도 않는다

    def test_유효_기간이_지나면_넘기지_않는다(self):
        self.warn('r1', datetime(2026, 12, 4, 21, 0, tzinfo=UTC))           # 한국 12/5 발표 → 12/11까지
        first = down(self.farm, TODAY)
        [t] = self.alerts(first)
        self.assertEqual(t.valid_until, date(2026, 12, 11))
        nxt = down(self.farm, TODAY + timedelta(days=1))
        self.assertFalse(self.alerts(nxt))

    def test_달력의_넘어감_표시가_실제_연결과_같다(self):
        self.warn('r1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        down(self.farm, TODAY)
        down(self.farm, TODAY + timedelta(days=1))
        c = Client()
        c.force_login(self.user)
        with mock.patch('agent.views._today_kst', return_value=TODAY + timedelta(days=1)):
            days = {d['date']: d for d in c.get(f'/api/farms/{self.farm.id}/log').json()['data']['days']}
        missed = [m for m in days['2026-12-11']['missed'] if m['title'].startswith('안동시')]
        self.assertEqual([m['carried'] for m in missed], [True])

    def test_같은_날_다시_만들어도_한_번만_넘긴다(self):
        self.warn('r1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        down(self.farm, TODAY)
        down(self.farm, TODAY + timedelta(days=1))
        b = down(self.farm, TODAY + timedelta(days=1), 'WARNING')
        [t] = self.alerts(b)
        self.assertEqual(t.carry_count, 1)
        self.assertEqual(DailyTodo.objects.filter(carried_from=t.carried_from).count(), 1)

    def test_날짜가_박힌_일반_할_일은_그대로_넘기지_않는다(self):
        old = DailyBrief.objects.create(farm=self.farm, brief_date=TODAY - timedelta(days=1), status='OK', summary='s',
                                        trigger='DAILY')
        DailyTodo.objects.create(brief=old, position=1, title='내일 비 오기 전에 약을 치세요', reason='r')
        self.assertFalse(down(self.farm, TODAY).todos.filter(title__startswith='내일').exists())


# ── 3. 같은 예측 기준 주의 판매 추천은 14일이 지나도 다시 만들지 않는다 (실제 계산 경로) ─────────


class SaleSourceTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.farm.stage = 'SELLING'
        cls.farm.save()
        cls.market = Market.objects.create(market_id='370401', name='안동', sido='경북', lat=0, lng=0, is_collect=True)

    def forecast(self, base_week, horizons=4):
        for h in range(1, horizons + 1):
            Forecast.objects.create(item=self.apple, market=self.market, base_week=base_week, horizon=h,
                                    target_week=base_week + timedelta(weeks=h - 1), pred_price=Decimal(3000),
                                    lower80=Decimal(2800), upper80=Decimal(3500), last_week_price=Decimal(3000),
                                    model_version='v1', created_at=timezone.now())

    def run_on(self, day):
        with mock.patch('prices.forecast_views._today_kst', return_value=day):
            return down(self.farm, day)

    def sales(self, b):
        return [(t.ref, t.state, t.carry_count) for t in b.todos.all() if t.ref.startswith('sale:')]

    def test_실제_예측_기준_주로_식별하고_14일이_지나도_다시_만들지_않는다(self):
        self.forecast(date(2026, 12, 7))                                   # 대상 주 12/7~12/28 → 1/3까지
        first = self.run_on(TODAY)
        [(ref, _, _)] = self.sales(first)
        self.assertEqual(ref, f'sale:{self.apple.item_id}:2026-12-07')
        self.assertEqual(first.todos.get(ref=ref).valid_until, date(2027, 1, 3))
        handle(first.todos.get(ref=ref), 'DONE')
        for n in (13, 14, 15, 20):
            self.assertEqual(self.sales(self.run_on(TODAY + timedelta(days=n))), [], n)

    def test_건너뛴_뒤_14일이_지나도_다시_만들지_않고_새_기준_주는_새로_만든다(self):
        self.forecast(date(2026, 12, 7))
        first = self.run_on(TODAY)
        handle(first.todos.get(ref__startswith='sale:'), 'SKIPPED')
        self.assertEqual(self.sales(self.run_on(TODAY + timedelta(days=14))), [])
        self.forecast(date(2026, 12, 28))                                  # 연말·연초에 걸친 새 기준 주
        nxt = self.run_on(date(2026, 12, 29))
        self.assertEqual(self.sales(nxt), [(f'sale:{self.apple.item_id}:2026-12-28', 'OPEN', 0)])
        self.assertEqual(nxt.todos.get(ref__startswith='sale:').valid_until, date(2027, 1, 24))

    def test_대상_주가_모두_지난_예측으로는_만들지_않는다(self):
        self.forecast(date(2026, 11, 9), horizons=2)                       # 11/9~11/22 → 이미 지남
        self.assertEqual(self.sales(self.run_on(TODAY)), [])

    def test_예측이_없는_품목은_정산일로_식별한다(self):
        pear = Item.objects.create(at_code='0602', name='배', category='과실류')
        farm = MyFarm.objects.create(user=self.user, item=pear, stage='SELLING', expected_volume_kg=100)

        def settle(day):
            SettlePrice.objects.create(trade_date=day, market=self.market, item=pear, grade='ALL', avg_price=3000,
                                       min_price=3000, max_price=3000, volume_kg=2000)
        settle(date(2026, 12, 10))
        with mock.patch('prices.forecast_views._today_kst', return_value=TODAY):
            first = down(farm, TODAY)
        [t] = [t for t in first.todos.all() if t.ref.startswith('sale:')]
        self.assertEqual((t.ref, t.valid_until), (f'sale:{pear.item_id}:settle:2026-12-10', date(2026, 12, 16)))
        handle(t, 'DONE')
        self.assertFalse(down(farm, TODAY + timedelta(days=1)).todos.filter(ref__startswith='sale:').exists())
        settle(date(2026, 12, 14))
        nxt = down(farm, date(2026, 12, 15))
        self.assertEqual([x.ref for x in nxt.todos.all() if x.ref.startswith('sale:')],
                         [f'sale:{pear.item_id}:settle:2026-12-14'])


# ── 4. 같은 task_key라도 다른 작업은 막지 않는다 (진짜 같은 task_key로) ──────────────


class SameTaskKeyTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for name in ('적화', '적과', '물빠짐 확인', '덕 정리'):
            FarmSchedule.objects.create(item=cls.apple, task_name=name, stage='생육과정(주요농작업)',
                                        start_month=11, start_period='상', end_month=1, end_period='하')

    def titles(self, b):
        return [t.title for t in b.todos.all()]

    def test_분류가_같은_다른_작업과_기타끼리는_막지_않는다(self):
        # 작업 이름 없이 분류만 보면 적화·적과는 둘 다 꽃솎기, 물빠짐 확인·덕 정리는 둘 다 기타다
        self.assertEqual(farmlog.task_key('적화 시기입니다', []), farmlog.task_key('적과 시기입니다', []))
        self.assertEqual(farmlog.task_key('적화 시기입니다', []), '꽃솎기')
        self.assertEqual({farmlog.task_key('물빠짐 확인 시기입니다', []), farmlog.task_key('덕 정리 시기입니다', [])}, {'기타'})
        first = down(self.farm, TODAY)
        for title in ('적화', '물빠짐 확인'):
            t = first.todos.get(title__startswith=title)
            handle(t, 'DONE')
            FarmLog.objects.filter(todo=t).update(task_key=farmlog.task_key(t.title, []))   # 분류만 남은 옛 일지처럼
        nxt = self.titles(down(self.farm, TODAY + timedelta(days=1)))
        self.assertIn('적과 시기입니다. 작업을 챙기세요', nxt)
        self.assertIn('덕 정리 시기입니다. 작업을 챙기세요', nxt)
        self.assertNotIn('적화 시기입니다. 작업을 챙기세요', nxt)          # 같은 작업·같은 기간은 막는다
        self.assertNotIn('물빠짐 확인 시기입니다. 작업을 챙기세요', nxt)
        later = self.titles(down(self.farm, date(2027, 1, 1)))            # 두 순 뒤: 새 추천 기간
        self.assertIn('적화 시기입니다. 작업을 챙기세요', later)

    def test_주간_기본_계획도_같은_기준(self):
        first = down(self.farm, TODAY)
        handle(first.todos.get(title__startswith='적화'), 'SKIPPED')
        down(self.farm, date(2026, 12, 14))
        items = [i.title for i in PlanItem.objects.filter(plan__week_start=date(2026, 12, 14))]
        self.assertIn('적과 시기입니다. 작업을 챙기세요', items)
        self.assertNotIn('적화 시기입니다. 작업을 챙기세요', items)


class ToolRefTest(Base):
    def test_특보_도구가_사건_식별과_발표_시각을_준다(self):
        e = SpecialEvent.objects.create(event_type='WARNING', sido='경상북도', sigungu='안동시',
                                        occurred_at=datetime(2026, 12, 11, 5, 10, tzinfo=UTC), title='t',
                                        source_url='', source_ref='x')
        Alert.objects.create(user=self.user, special_event=e)
        [ev] = tools.alerts(self.farm, TODAY)
        self.assertEqual((ev['ref'], ev['issued'].strftime('%H:%M'), ev['valid_until']),
                         (f'alert:{e.id}', '14:10', date(2026, 12, 17)))

"""Codex 4차 리뷰 B(2026-12-21) 회귀 테스트. 실제 SpecialEvent·Alert·Forecast·SettlePrice로 기본 할 일(FALLBACK)을 만든다.
1) 이미 지났거나 가격 근거가 없는 자료로는 새 할 일을 만들지 않는다
2) 주간 계획과 오늘 할 일이 같은 농작업을 같은 원본 자료(ref)로 본다"""
import json
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from alerts.models import Alert, SpecialEvent
from codes.models import Item, Market
from prices.models import Forecast, SettlePrice
from rag import llm

from . import brief, farmlog
from .models import DailyTodo, FarmLog, MyFarm, PlanItem, WeeklyPlan
from .tests_brief import TODAY, Base

UTC = dt_timezone.utc
LLM_DOWN = llm.LlmError('unavailable', 'x')
JEONJEONG = 'schedule:전정'


def down(farm, day, trigger='DAILY'):
    with mock.patch('rag.llm.run_tools', side_effect=LLM_DOWN), \
            mock.patch('prices.forecast_views._today_kst', return_value=day):
        return brief.generate(farm, day, trigger)


def refs(b, prefix):
    return [t.ref for t in b.todos.all() if t.ref.startswith(prefix)]


# ── 1. 지난 자료·가격 없는 자료 ──────────────────────────────────


class ExpiredAlertTest(Base):
    def warn(self, ref, kst_day):
        e = SpecialEvent.objects.create(event_type='WARNING', sido='경상북도', sigungu='안동시',
                                        occurred_at=datetime(kst_day.year, kst_day.month, kst_day.day, tzinfo=UTC) - timedelta(hours=3),
                                        title='안동시 한파주의보 발표', source_url='', source_ref=ref)   # 한국 그날 06시
        Alert.objects.create(user=self.user, special_event=e)
        return e

    def test_기간이_지난_특보는_처음_봐도_만들지_않는다(self):
        self.warn('old', date(2026, 12, 4))                    # 12/10까지 유효
        b = down(self.farm, TODAY)
        self.assertEqual(refs(b, 'alert:'), [])
        self.assertIn('전정 시기입니다. 작업을 챙기세요', [t.title for t in b.todos.all()])   # 다른 정상 후보는 남는다

    def test_유효_기간_마지막_날은_만들고_다음_날은_만들지_않는다(self):
        e = self.warn('edge', date(2026, 12, 5))               # 12/11까지 유효
        self.assertEqual(refs(down(self.farm, TODAY), 'alert:'), [f'alert:{e.id}'])
        DailyTodo.objects.all().delete()                       # 처음 보는 것으로 다시 본다
        self.assertEqual(refs(down(self.farm, TODAY + timedelta(days=1)), 'alert:'), [])

    def test_지난_특보와_새_특보가_같이_있으면_새_특보만(self):
        self.warn('old', date(2026, 12, 4))
        new = self.warn('new', date(2026, 12, 11))
        b = down(self.farm, TODAY)
        self.assertEqual(refs(b, 'alert:'), [f'alert:{new.id}'])
        self.assertEqual(refs(down(self.farm, TODAY, 'WARNING'), 'alert:'), [f'alert:{new.id}'])   # 같은 날 다시 만들어도


class SalePriceTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.market = Market.objects.create(market_id='370401', name='안동', sido='경북', lat=0, lng=0, is_collect=True)
        cls.pear = Item.objects.create(at_code='0602', name='배', category='과실류')
        cls.pear_farm = MyFarm.objects.create(user=cls.user, item=cls.pear, stage='SELLING', expected_volume_kg=100)

    def settle(self, day, price=3000):
        SettlePrice.objects.create(trade_date=day, market=self.market, item=self.pear, grade='ALL', avg_price=price,
                                   min_price=price, max_price=price, volume_kg=2000)

    def sale(self, day):
        b = down(self.pear_farm, day)
        return b, refs(b, 'sale:'), [t.title for t in b.todos.all() if t.title.startswith('판매 추천')]

    def test_정산_자료가_없으면_만들지_않고_요약도_없다고_한다(self):
        b, got, titles = self.sale(date(2026, 12, 12))
        self.assertEqual((got, titles, b.summary), ([], [], brief.NO_TODO))

    def test_지난_정산일로는_처음_봐도_만들지_않는다(self):
        self.settle(date(2026, 11, 20))                        # 11/26까지 유효
        self.assertEqual(self.sale(date(2026, 12, 12))[1:], ([], []))

    def test_정산일_6일_뒤까지만_만들고_새_정산일은_만든다(self):
        self.settle(date(2026, 12, 10))
        self.assertEqual(self.sale(date(2026, 12, 16))[1], [f'sale:{self.pear.item_id}:settle:2026-12-10'])
        DailyTodo.objects.all().delete()
        self.assertEqual(self.sale(date(2026, 12, 17))[1], [])
        self.settle(date(2026, 12, 17))
        self.assertEqual(self.sale(date(2026, 12, 18))[1], [f'sale:{self.pear.item_id}:settle:2026-12-17'])

    def test_가격이_모두_비면_만들지_않는다(self):
        with mock.patch('prices.forecast_views.market_prices',
                        return_value=([{'market_id': '370401', 'market_name': '안동', 'avg_price': None, 'volume_kg': 0.0}],
                                      date(2026, 12, 10))):
            self.assertEqual(self.sale(date(2026, 12, 11))[1:], ([], []))


class ForecastSaleTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.farm.stage = 'SELLING'
        cls.farm.save()
        cls.market = Market.objects.create(market_id='370401', name='안동', sido='경북', lat=0, lng=0, is_collect=True)

    def forecast(self, base_week, horizons):
        for h in range(1, horizons + 1):
            Forecast.objects.create(item=self.apple, market=self.market, base_week=base_week, horizon=h,
                                    target_week=base_week + timedelta(weeks=h - 1), pred_price=Decimal(3000),
                                    lower80=Decimal(2800), upper80=Decimal(3500), last_week_price=Decimal(3000),
                                    model_version='v1', created_at=timezone.now())

    def test_마지막_대상_주의_일요일까지만(self):
        self.forecast(date(2026, 11, 30), 2)                   # 대상 주 11/30·12/7 → 12/13까지
        self.assertEqual(refs(down(self.farm, date(2026, 12, 13)), 'sale:'), [f'sale:{self.apple.item_id}:2026-11-30'])
        DailyTodo.objects.all().delete()
        self.assertEqual(refs(down(self.farm, date(2026, 12, 14)), 'sale:'), [])


# ── 2. 주간 계획과 오늘 할 일이 같은 농작업을 같게 본다 ──────────────────────────────────


class PlanScheduleRefTest(Base):
    def jeon(self, b):
        return [(t.carry_count, t.plan_item_id is not None) for t in b.todos.all() if t.title.startswith('전정')]

    def test_계획에서_나온_농작업이_세_번_넘어와_멈추면_새로_만들지_않는다(self):
        got = [self.jeon(down(self.farm, date(2026, 12, 7) + timedelta(days=n))) for n in range(6)]
        self.assertEqual(got, [[(0, True)], [(1, True)], [(2, True)], [(3, True)], [], []])
        self.assertEqual(PlanItem.objects.get(plan__week_start=date(2026, 12, 7)).ref, JEONJEONG)
        self.assertEqual(self.jeon(down(self.farm, date(2026, 12, 21))), [(0, True)])   # 새 추천 기간(하순)에는 다시

    def test_일요일에_만든_일과_월요일_계획이_한_건으로_합쳐진다(self):
        WeeklyPlan.objects.create(farm=self.farm, week_start=date(2026, 12, 7), summary='s', status='OK')   # 전정 없는 계획
        sunday = down(self.farm, date(2026, 12, 13))
        [src] = [t for t in sunday.todos.all() if t.title.startswith('전정')]
        self.assertEqual((src.ref, src.plan_item_id), (JEONJEONG, None))
        monday = down(self.farm, date(2026, 12, 14))
        item = PlanItem.objects.get(plan__week_start=date(2026, 12, 14))
        [t] = [t for t in monday.todos.all() if t.title.startswith('전정')]
        self.assertEqual((t.carry_count, t.carried_from_id, t.plan_item_id, t.ref), (1, src.id, item.id, JEONJEONG))
        again = down(self.farm, date(2026, 12, 14), 'WARNING')
        self.assertEqual(self.jeon(again), [(1, True)])
        tue = down(self.farm, date(2026, 12, 15))
        self.assertEqual(self.jeon(tue), [(2, True)])
        handle_todo = tue.todos.get(title__startswith='전정')
        farmlog.set_state(handle_todo, 'DONE', timezone.now(), date(2026, 12, 15))
        self.assertEqual((PlanItem.objects.get(pk=item.pk).state, FarmLog.objects.filter(todo=handle_todo).count()), ('DONE', 1))
        farmlog.set_state(handle_todo, 'OPEN', timezone.now(), date(2026, 12, 15))
        self.assertEqual((PlanItem.objects.get(pk=item.pk).state, FarmLog.objects.filter(todo=handle_todo).count()), ('PLANNED', 0))

    def test_일일에서_끝낸_일은_주간이_주간에서_끝낸_일은_일일이_다시_만들지_않는다(self):
        for state in ('DONE', 'SKIPPED'):
            DailyTodo.objects.all().delete()
            WeeklyPlan.objects.all().delete()
            WeeklyPlan.objects.create(farm=self.farm, week_start=date(2026, 12, 7), summary='s', status='OK')
            sunday = down(self.farm, date(2026, 12, 13))
            farmlog.set_state(sunday.todos.get(title__startswith='전정'), state, timezone.now(), date(2026, 12, 13))
            down(self.farm, date(2026, 12, 14))
            self.assertFalse(PlanItem.objects.filter(plan__week_start=date(2026, 12, 14), ref=JEONJEONG).exists(), state)
        WeeklyPlan.objects.all().delete()
        DailyTodo.objects.all().delete()
        monday = down(self.farm, date(2026, 12, 7))
        farmlog.set_state(monday.todos.get(title__startswith='전정'), 'SKIPPED', timezone.now(), date(2026, 12, 7))
        self.assertEqual(PlanItem.objects.get(plan__week_start=date(2026, 12, 7)).state, 'SKIPPED')
        self.assertEqual(self.jeon(down(self.farm, date(2026, 12, 8))), [])


# ── 최종 확인 리뷰: 주간 FALLBACK 계획 뒤 일일 LLM이 살아났을 때 ──────────────────────────────


class PlanFallbackDailyLlmTest(Base):
    def run_with(self, daily_titles):
        """주간 계획 LLM은 실패(FALLBACK), 오늘 할 일 LLM은 정상: daily_titles를 실제 도구 근거 1번과 함께 낸다"""
        from . import plan
        answer = json.dumps({'summary': '오늘 할 일', 'todos': [{'title': t, 'reason': '이유', 'sources': [1]}
                                                                for t in daily_titles]}, ensure_ascii=False)

        def run(system, messages, tools, execute, **kw):
            if system == plan.SYSTEM:
                raise LLM_DOWN
            execute('farm_schedule', {})
            return [llm.LlmResult(text=answer, model='m', input_tokens=1, output_tokens=1)], [('farm_schedule', {})]
        with mock.patch('rag.llm.run_tools', side_effect=run):
            return brief.generate(self.farm, TODAY, 'DAILY')

    def rows(self, b):
        return [(t.title, t.ref, t.plan_item_id) for t in b.todos.all()]

    def test_계획과_같은_제목을_LLM이_내도_계획에서_온_한_건만(self):
        b = self.run_with(['전정 시기입니다. 작업을 챙기세요'])
        item = PlanItem.objects.get(plan__week_start=date(2026, 12, 7))
        self.assertEqual((item.plan.status, b.status), ('FALLBACK', 'OK'))
        self.assertEqual(self.rows(b), [('전정 시기입니다. 작업을 챙기세요', JEONJEONG, item.id)])
        self.assertEqual(self.rows(self.run_with(['전정 시기입니다. 작업을 챙기세요'])),   # 같은 날 다시 만들어도
                         [('전정 시기입니다. 작업을 챙기세요', JEONJEONG, item.id)])

    def test_다른_제목의_LLM_할_일은_그대로_둔다(self):
        b = self.run_with(['과원 배수로를 정비하세요'])
        item = PlanItem.objects.get(plan__week_start=date(2026, 12, 7))
        self.assertEqual(self.rows(b), [('전정 시기입니다. 작업을 챙기세요', JEONJEONG, item.id),
                                        ('과원 배수로를 정비하세요', '', None)])
        self.assertEqual(len(b.todos.get(ref='').sources), 1)

"""내 농사 도우미 도구 묶음 (K65, REQ-AGT-003). 테스트 러너가 찾도록 tests 패키지가 아니라 같은 이름 규칙의 파일."""
from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from accounts.models import UserProfile
from alerts.models import Alert, SpecialEvent
from codes.models import Item, Market
from farming.models import FarmSchedule, WeeklyFarmInfo
from prices.models import Forecast, SettlePrice
from weather import current as wx

from . import tools
from .models import MyFarm

TODAY = date(2026, 12, 11)        # 금요일. 이번 주 월요일 = 12/7
THIS_WEEK = date(2026, 12, 7)
KEYS = {'title', 'source_label', 'url', 'source_type', 'text'}


class ForecastSummaryTest(SimpleTestCase):
    def test_가장_최근에_올라온_발표_시각을_고른다(self):
        at = lambda h, m: datetime(2026, 12, 11, h, m, tzinfo=wx.KST)
        self.assertEqual(wx.forecast_base(at(9, 0)).hour, 8)
        self.assertEqual(wx.forecast_base(at(8, 10)).hour, 5)        # 8시 발표는 아직 안 올라왔다
        base = wx.forecast_base(at(1, 0))
        self.assertEqual((base.day, base.hour), (10, 23))            # 자정 뒤에는 전날 23시 발표

    def test_날짜별_최저_최고_기온과_강수를_모은다(self):
        def r(d, cat, v):
            return {'fcstDate': d, 'category': cat, 'fcstValue': v}
        rows = [r('20261211', 'TMP', '3'), r('20261211', 'TMP', '-2'), r('20261211', 'POP', '20'),
                r('20261211', 'PTY', '0'),
                r('20261212', 'TMP', '-8'), r('20261212', 'TMP', '1'), r('20261212', 'POP', '70'),
                r('20261212', 'PTY', '3'), r('20261212', 'PTY', '3'),
                r('20261214', 'TMP', '5')]                          # 3일 범위 밖
        self.assertEqual(wx.summarize_forecast(rows, TODAY), [
            {'date': '2026-12-11', 'min_c': -2.0, 'max_c': 3.0, 'pop_pct': 20.0, 'precip': []},
            {'date': '2026-12-12', 'min_c': -8.0, 'max_c': 1.0, 'pop_pct': 70.0, 'precip': ['눈']}])


class ToolsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user('farmer', password='pw12345678')
        cls.profile = UserProfile.objects.create(user=cls.user, sido='경북', sigungu='안동시')
        cls.apple = Item.objects.create(at_code='0601', name='사과', category='과실류', is_forecast=True)
        cls.pear = Item.objects.create(at_code='0602', name='배', category='과실류')
        cls.market = Market.objects.create(market_id='370401', name='안동', sido='경북', lat=0, lng=0, is_collect=True)
        cls.farm = MyFarm.objects.create(user=cls.user, item=cls.apple, stage='SELLING', expected_volume_kg=500)

    def test_자료가_없으면_모든_도구가_빈_목록이다(self):
        for name in tools.TOOLS:
            self.assertEqual(tools.run(name, self.farm, TODAY), [], name)

    def test_없는_도구_이름은_KeyError(self):
        with self.assertRaises(KeyError):
            tools.run('nope', self.farm, TODAY)

    def test_작업_이름으로_전체_일정에서_찾는다(self):
        """12월에는 가까운 작업 3건에 들지 않는 5월 작업도 이름으로 찾는다 (가까운 3건 제한은 그대로)"""
        for task, sm, em in (('전정', 12, 2), ('거름주기', 1, 1), ('가지 유인', 2, 2), ('꽃가루 준비', 3, 3),
                             ('꽃솎기, 열매솎기', 5, 5)):
            FarmSchedule.objects.create(item=self.apple, task_name=task, stage='생육과정(주요농작업)',
                                        start_month=sm, start_period='상', end_month=em, end_period='하')
        [near] = tools.farm_schedule(self.farm, TODAY)
        self.assertNotIn('열매솎기', near['text'])
        [e] = tools.task_schedule(self.farm, TODAY, '열매 솎기')
        self.assertEqual(set(e), KEYS)
        self.assertEqual(e['source_type'], 'farm_schedule')
        self.assertIn('- 꽃솎기, 열매솎기: 5월 상순~5월 하순', e['text'])
        self.assertNotIn('거름주기', e['text'])
        self.assertEqual(tools.task_schedule(MyFarm(user=self.user, item=self.pear), TODAY, '전정'), [])

    def test_농작업일정은_지금과_앞으로를_적는다(self):
        for task, sm, em in (('전정', 12, 2), ('수확', 9, 10)):
            FarmSchedule.objects.create(item=self.apple, task_name=task, stage='생육과정(주요농작업)',
                                        start_month=sm, start_period='상', end_month=em, end_period='하')
        [e] = tools.farm_schedule(self.farm, TODAY)
        self.assertEqual(set(e), KEYS)
        self.assertIn('- 지금: 전정 (농작업, 12월 상순~2월 하순)', e['text'])
        self.assertIn('- 앞으로: 수확 (9월 상순~10월 하순, 약 260일 뒤 시작)', e['text'])

    def test_주간농사정보는_내_품목_분야만(self):
        WeeklyFarmInfo.objects.create(
            content_no=49, title='주간농사정보 제 49호', week_start=THIS_WEEK, week_end=THIS_WEEK + timedelta(days=6),
            registered_on=THIS_WEEK, pdf_url='https://www.nongsaro.go.kr/a.pdf', collected_at=timezone.now(),
            summary=[{'section': '채소', 'items': ['배추 수확']}, {'section': '과수', 'items': ['(동해 예방) 줄기 싸매기']}])
        [e] = tools.weekly_farm_info(self.farm, TODAY)
        self.assertIn('- (동해 예방) 줄기 싸매기', e['text'])
        self.assertNotIn('배추', e['text'])
        self.assertEqual(e['url'], 'https://www.nongsaro.go.kr/a.pdf')

    def test_날씨는_좌표가_있을_때_지금과_예보를_적는다(self):
        cur = {'summary': '맑음', 'temp_c': -1.5}
        days = [{'date': '2026-12-11', 'min_c': -2.0, 'max_c': 3.0, 'pop_pct': 20.0, 'precip': []},
                {'date': '2026-12-12', 'min_c': -8.0, 'max_c': 1.0, 'pop_pct': 70.0, 'precip': ['눈']}]
        with mock.patch('weather.current.current_weather', return_value=cur) as c, \
                mock.patch('weather.current.daily_forecast', return_value=days):
            self.assertEqual(tools.weather(self.farm, TODAY), [])           # 좌표 없음: 부르지 않는다
            c.assert_not_called()
            UserProfile.objects.filter(pk=self.profile.pk).update(lat=Decimal('36.568'), lng=Decimal('128.729'))
            farm = MyFarm.objects.get(pk=self.farm.pk)
            [e] = tools.weather(farm, TODAY)
        self.assertEqual(e['title'], '경북 안동시 날씨와 3일 예보')
        self.assertEqual(e['text'].split('\n'), [
            '- 지금: 맑음, 기온 -1.5도',
            '- 오늘(남은 시간): 최저 -2도, 최고 3도, 강수확률 최대 20%',
            '- 12월 12일(토): 최저 -8도, 최고 1도, 강수확률 최대 70% (눈)'])

    def test_알림은_최근_것만_대응_요령과_함께_다른_품목은_뺀다(self):
        def event(ref, **kw):
            fields = dict(event_type='WARNING', sido='경북', sigungu='안동시', title='안동시 한파주의보 발표',
                          occurred_at=datetime(2026, 12, 10, 7, tzinfo=tz.utc), detail={'warning_type': '한파'},
                          source_url='https://www.weather.go.kr', source_ref=ref)
            fields.update(kw)
            return SpecialEvent.objects.create(**fields)
        Alert.objects.create(user=self.user, special_event=event('a'))
        Alert.objects.create(user=self.user, special_event=event(
            'b', event_type='IMPORT_SURGE', item=self.pear, title='배 수입량 급증', detail={}))
        old = Alert.objects.create(user=self.user, special_event=event('c', title='지난 특보'))
        Alert.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=8))
        [e] = tools.alerts(self.farm, TODAY)
        self.assertEqual((e['title'], e['source_label'], e['url']),
                         ('안동시 한파주의보 발표', '기상특보', 'https://www.weather.go.kr'))
        self.assertIn('12월 10일(목) 발표', e['text'])
        self.assertIn('- 대비: ', e['text'])

    def test_가격_흐름은_끝난_주끼리_비교한다(self):
        for day, price in ((date(2026, 11, 24), 3000), (date(2026, 12, 1), 3300), (date(2026, 12, 8), 9999)):
            SettlePrice.objects.create(trade_date=day, market=self.market, item=self.apple, grade='ALL',
                                       avg_price=price, min_price=price, max_price=price, volume_kg=2000)
        [e] = tools.price_trend(self.farm, TODAY)
        lines = e['text'].split('\n')
        self.assertEqual(lines[0], '- 11월 23일 주: 3,000원/kg, 거래 물량 2.0톤')
        self.assertIn('11월 30일 주 평균은 11월 23일 주보다 +10.0% 였다.', lines)
        self.assertIn('이번 주는 아직 끝나지 않아 며칠치 평균이다.', lines)

    def test_판매_추천은_판매_중일_때만_계산_결과를_적는다(self):
        for h in (1, 2):
            Forecast.objects.create(
                item=self.apple, market=self.market, base_week=THIS_WEEK, horizon=h,
                target_week=THIS_WEEK + timedelta(weeks=h - 1), pred_price=Decimal(3000 + h * 100),
                lower80=Decimal(2800), upper80=Decimal(3500), last_week_price=Decimal(3000),
                model_version='v1', created_at=timezone.now())
        with mock.patch('prices.forecast_views._today_kst', return_value=TODAY):
            [e] = tools.sale_recommendation(self.farm, TODAY)
            self.assertIn('물량 500.0kg', e['text'])
            self.assertIn('1순위: 안동, 2026-12-14 주, 예측가 3,200원/kg', e['text'])
            self.farm.expected_volume_kg = None
            self.assertIn('100kg 기준으로 계산했다', tools.sale_recommendation(self.farm, TODAY)[0]['text'])
            self.farm.stage = 'GROWING'
            self.assertEqual(tools.sale_recommendation(self.farm, TODAY), [])

"""오늘 할 일 만들기와 API (K66: REQ-AGT-003, 004). LLM은 rag.llm.run_tools를 가짜로 바꾼다."""
import io
import json
from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.utils import timezone

from accounts.models import UserProfile
from alerts.models import Alert, SpecialEvent
from api.models import CollectLog
from codes.models import Item, Market
from farming.models import FarmSchedule
from prices.models import Forecast
from rag import llm
from rag.dose_filter import DOSE_TOKEN

from . import brief, farmlog
from .models import DailyBrief, DailyTodo, MyFarm

TODAY = date(2026, 12, 11)


EMPTY_PLAN = {'summary': '', 'items': []}


def fake_llm(answer, call=('farm_schedule',), plan_answer=EMPTY_PLAN):
    """run_tools 대역: call의 도구를 실제로 실행(근거 번호가 매겨진다)한 뒤 answer(dict 또는 글자)를 답으로 돌려준다.
    주간 계획 호출(시스템 프롬프트가 plan.SYSTEM)에는 plan_answer를 준다. 기본은 빈 계획 (오늘 할 일만 보는 테스트용)."""
    from . import plan

    def run(system, messages, tools, execute, **kw):
        for name in call:
            execute(name, {})
        reply = plan_answer if system == plan.SYSTEM else answer
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return ([llm.LlmResult(text=text, model='claude-haiku-5-5', input_tokens=100, output_tokens=40,
                               cache_read_tokens=50)], [(n, {}) for n in call])
    return mock.patch('rag.llm.run_tools', side_effect=run)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user('farmer', password='pw12345678')
        cls.other = User.objects.create_user('other', password='pw12345678')
        UserProfile.objects.create(user=cls.user, sido='경상북도', sigungu='안동시')
        cls.apple = Item.objects.create(at_code='0601', name='사과', category='과실류', is_forecast=True)
        FarmSchedule.objects.create(item=cls.apple, task_name='전정', stage='생육과정(주요농작업)',
                                    start_month=12, start_period='상', end_month=2, end_period='하')
        cls.farm = MyFarm.objects.create(user=cls.user, item=cls.apple, stage='GROWING')


class GenerateTest(Base):
    def test_근거_번호가_맞는_할_일만_저장하고_약제_사용량을_가린다(self):
        answer = {'summary': '전정을 시작하세요.', 'todos': [
            {'title': '전정을 시작하세요', 'reason': '만코제브 수화제를 500배로 희석해 뿌립니다.', 'sources': [1]},
            {'title': '근거 없는 일', 'reason': '이유', 'sources': []},
            {'title': '없는 번호', 'reason': '이유', 'sources': [9]}]}
        with fake_llm(answer):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        self.assertEqual((b.status, b.summary, b.tool_calls, b.input_tokens, b.output_tokens),
                         ('OK', '전정을 시작하세요.', 1, 150, 40))
        [todo] = b.todos.all()
        self.assertEqual((todo.title, todo.position), ('전정을 시작하세요', 1))
        self.assertIn(DOSE_TOKEN, todo.reason)
        self.assertNotIn('500배', todo.reason)
        self.assertEqual(todo.sources, [{'title': '사과 농작업일정 (12월 11일(금) 기준)',
                                         'source_label': '농촌진흥청 농사로 농작업일정', 'url': '',
                                         'source_type': 'farm_schedule'}])

    def test_할_일이_없으면_지어내지_않는다(self):
        with fake_llm({'summary': '', 'todos': []}):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        self.assertEqual((b.status, b.summary, b.todos.count()), ('OK', brief.NO_TODO, 0))

    def test_LLM이_실패하거나_형식이_틀리면_기본_할_일(self):
        for patch in (mock.patch('rag.llm.run_tools', side_effect=llm.LlmError('unavailable', 'x')),
                      fake_llm('죄송합니다')):
            with patch:
                b = brief.generate(self.farm, TODAY, 'DAILY')
            self.assertEqual((b.status, b.model, b.input_tokens), ('FALLBACK', '', 0))
            self.assertEqual([t.title for t in b.todos.all()], ['전정 시기입니다. 작업을 챙기세요'])
        self.assertEqual(DailyBrief.objects.count(), 1)     # 같은 날 다시 만들어도 한 행

    def test_다시_만들면_체크한_일은_두고_나머지만_바꾼다(self):
        def todo(title):
            return {'title': title, 'reason': '이유', 'sources': [1]}
        with fake_llm({'summary': 's', 'todos': [todo('가'), todo('나')]}):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        b.todos.filter(title='가').update(state='DONE', done_at=timezone.now())
        with fake_llm({'summary': 's2', 'todos': [todo('가'), todo('다')]}):
            b = brief.generate(self.farm, TODAY, 'WARNING')
        self.assertEqual((b.trigger, b.summary), ('WARNING', 's2'))
        self.assertEqual([(t.title, t.position, t.done_at is not None) for t in b.todos.all()],
                         [('가', 1, True), ('다', 2, False)])

    def test_최근_일지와_넘어온_일을_질문에_넣는다(self):
        old = DailyBrief.objects.create(farm=self.farm, brief_date=TODAY - timedelta(days=1), status='OK',
                                        summary='s', trigger='DAILY')
        done = DailyTodo.objects.create(brief=old, position=1, title='전정을 시작하세요', reason='r')
        DailyTodo.objects.create(brief=old, position=2, title='남은 일', reason='r')
        farmlog.set_state(done, 'DONE', timezone.now(), TODAY - timedelta(days=1))
        q = brief.question(self.farm, TODAY)
        self.assertIn('오늘: 2026-12-11 (금요일)', q)
        self.assertIn('단계: 재배 중', q)
        self.assertIn('지역: 경상북도 안동시', q)
        self.assertIn('- 12월 10일: 전정을 시작하세요 (작업: 전정, 했음)', q)
        self.assertIn('오늘로 넘어온 일 (이미 목록에 있음): 남은 일', q)


class BriefApiTest(Base):
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)
        patcher = mock.patch('agent.views._today_kst', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self):
        with fake_llm({'summary': 's', 'todos': [{'title': '전정을 시작하세요', 'reason': '이유', 'sources': [1]}]}) as run:
            res = self.client.post(f'/api/farms/{self.farm.id}/brief')
        return res, run

    def test_로그인이_필요하다(self):
        anon = Client()
        self.assertEqual(anon.get('/api/briefs/today').status_code, 401)
        self.assertEqual(anon.post(f'/api/farms/{self.farm.id}/brief').status_code, 401)
        self.assertEqual(anon.patch('/api/todos/1', {'done': True}, 'application/json').status_code, 401)

    def test_없으면_null_만들면_보이고_두_번째는_다시_만들지_않는다(self):
        res = self.client.get('/api/briefs/today').json()
        self.assertEqual((res['data'][0]['farm']['item_name'], res['data'][0]['brief']), ('사과', None))
        self.assertEqual(res['meta']['today'], '2026-12-11')
        first, _ = self.make()
        self.assertEqual(first.status_code, 201)
        second, run = self.make()
        self.assertEqual(second.status_code, 200)
        run.assert_not_called()
        data = self.client.get('/api/briefs/today').json()['data'][0]['brief']
        self.assertEqual((data['status'], data['date'], data['todos'][0]['title'], data['todos'][0]['done']),
                         ('OK', '2026-12-11', '전정을 시작하세요', False))

    def test_체크와_체크_취소(self):
        self.make()
        todo = DailyTodo.objects.get()
        url = f'/api/todos/{todo.id}'
        res = self.client.patch(url, {'done': True}, 'application/json')
        self.assertEqual((res.status_code, res.json()['data']['done']), (200, True))
        self.assertIsNotNone(res.json()['data']['done_at'])
        res = self.client.patch(url, {'done': False}, 'application/json')
        self.assertEqual((res.json()['data']['done'], res.json()['data']['done_at']), (False, None))
        self.assertEqual(self.client.patch(url, {}, 'application/json').status_code, 400)

    def test_남의_것은_404(self):
        self.make()
        todo = DailyTodo.objects.get()
        self.client.force_login(self.other)
        self.assertEqual(self.client.patch(f'/api/todos/{todo.id}', {'done': True}, 'application/json').status_code, 404)
        self.assertEqual(self.client.post(f'/api/farms/{self.farm.id}/brief').status_code, 404)
        self.assertEqual(self.client.get('/api/briefs/today').json()['data'], [])


class DailyRunTest(Base):
    """아침 배치 (make_briefs → brief.run_daily): 필요한 것만 만든다."""
    FRESH = datetime(2026, 12, 11, 7, 30, tzinfo=ZoneInfo('Asia/Seoul'))
    TODO = {'summary': 's', 'todos': [{'title': '전정을 시작하세요', 'reason': '이유', 'sources': [1]}]}

    def run_at(self, hour, minute=0, answer=None, call=('farm_schedule',), **kw):
        now = datetime(2026, 12, 11, hour, minute, tzinfo=ZoneInfo('Asia/Seoul'))
        with fake_llm(answer or self.TODO, call) as run, mock.patch('django.utils.timezone.now', return_value=now):
            count = brief.run_daily(TODAY, self.FRESH, now, **kw)
        return count, run.call_count

    def test_없으면_만들고_다시_돌리면_건너뛴다(self):
        # 그 주 첫 생성: 주간 계획 1회 + 오늘 할 일 1회. 같은 주 다시 만들 때는 오늘 할 일 1회뿐
        self.assertEqual(self.run_at(7, 40), ({'made': 1, 'fallback': 0, 'failed': 0}, 2))
        self.assertEqual(self.run_at(7, 50), ({'made': 0, 'fallback': 0, 'failed': 0}, 0))
        self.assertEqual(self.run_at(8, 0, force=True), ({'made': 1, 'fallback': 0, 'failed': 0}, 1))
        self.assertEqual(DailyBrief.objects.count(), 1)

    def test_기준_시각_전에_만든_것은_다시_만든다(self):
        self.run_at(6, 0)                                  # 회원이 이른 아침 홈에서 만든 것과 같은 상태
        self.assertEqual(self.run_at(7, 40)[0]['made'], 1)

    def test_기본_할_일은_한_시간_뒤에_다시_만들어_본다(self):
        self.assertEqual(self.run_at(7, 40, answer='형식 오류')[0], {'made': 1, 'fallback': 1, 'failed': 0})
        self.assertEqual(self.run_at(8, 0)[0]['made'], 0)
        self.assertEqual(self.run_at(8, 45)[0], {'made': 1, 'fallback': 0, 'failed': 0})
        self.assertEqual(DailyBrief.objects.get().status, 'OK')

    def test_판매_중인_예측_품목은_새_예측이_나오면_다시_만든다(self):
        self.run_at(7, 40)
        market = Market.objects.create(market_id='370401', name='안동', sido='경북', lat=0, lng=0, is_collect=True)
        Forecast.objects.create(item=self.apple, market=market, base_week=date(2026, 12, 7), horizon=1,
                                target_week=date(2026, 12, 7), pred_price=3000, lower80=2800, upper80=3300,
                                model_version='v1', created_at=datetime(2026, 12, 11, 8, 5, tzinfo=ZoneInfo('Asia/Seoul')))
        self.assertEqual(self.run_at(8, 10)[0]['made'], 0)             # 재배 중이면 예측과 상관없다
        MyFarm.objects.filter(pk=self.farm.pk).update(stage='SELLING')
        self.assertEqual(self.run_at(8, 10)[0]['made'], 1)
        self.assertEqual(self.run_at(8, 20)[0]['made'], 0)

    def test_기상특보_알림이_오면_그_회원_것만_다시_만들고_체크한_일은_둔다(self):
        pear = Item.objects.create(at_code='0602', name='배', category='과실류')
        MyFarm.objects.create(user=self.other, item=pear)
        self.assertEqual(self.run_at(7, 40)[0]['made'], 2)
        DailyTodo.objects.filter(brief__farm=self.farm).update(state='DONE', done_at=timezone.now())
        event = SpecialEvent.objects.create(
            event_type='WARNING', sido='경상북도', sigungu='안동시', title='안동시 한파주의보 발표',
            occurred_at=datetime(2026, 12, 11, 9, 0, tzinfo=ZoneInfo('Asia/Seoul')), detail={'warning_type': '한파'},
            source_url='https://www.weather.go.kr', source_ref='w1')
        alert = Alert.objects.create(user=self.user, special_event=event)
        Alert.objects.filter(pk=alert.pk).update(created_at=datetime(2026, 12, 11, 9, 1, tzinfo=ZoneInfo('Asia/Seoul')))
        answer = {'summary': '한파에 대비하세요.', 'todos': [
            {'title': '전정을 시작하세요', 'reason': '이유', 'sources': [1]},
            {'title': '나무 밑동을 싸 주세요', 'reason': '한파주의보가 발표됐습니다.', 'sources': [1]}]}
        self.assertEqual(self.run_at(9, 10, answer=answer, call=('alerts',)), ({'made': 1, 'fallback': 0, 'failed': 0}, 1))
        b = DailyBrief.objects.get(farm=self.farm)
        self.assertEqual((b.trigger, b.summary), ('WARNING', '한파에 대비하세요.'))
        self.assertEqual([(t.title, t.done_at is not None) for t in b.todos.all()],
                         [('전정을 시작하세요', True), ('나무 밑동을 싸 주세요', False)])
        self.assertEqual(b.todos.last().sources[0]['source_type'], 'alert')
        self.assertEqual(self.run_at(9, 20)[0]['made'], 0)             # 같은 알림으로 두 번 만들지 않는다

    def test_한_건이_실패해도_나머지는_만든다(self):
        pear = Item.objects.create(at_code='0602', name='배', category='과실류')
        MyFarm.objects.create(user=self.other, item=pear)
        real = brief.generate
        with mock.patch('agent.brief.generate', side_effect=lambda f, *a: 1 / 0 if f.item_id == pear.pk else real(f, *a)), \
                self.assertLogs('agent.brief', level='ERROR'):
            self.assertEqual(self.run_at(7, 40)[0], {'made': 1, 'fallback': 0, 'failed': 1})


class MakeBriefsCommandTest(Base):
    def call(self, hour, *args):
        now = datetime(2026, 12, 11, hour, 0, tzinfo=ZoneInfo('Asia/Seoul'))
        out = io.StringIO()
        with fake_llm(DailyRunTest.TODO), mock.patch('django.utils.timezone.now', return_value=now):
            call_command('make_briefs', *args, stdout=out)
        return out.getvalue()

    def test_기준_시각_전에는_건너뛰고_만들면_기록을_남긴다(self):
        self.assertIn('건너뜀', self.call(7, '--after', '07:30'))
        self.assertEqual(DailyBrief.objects.count(), 0)
        self.assertIn('1건 만듦', self.call(8, '--after', '07:30'))
        log = CollectLog.objects.get(source='brief')
        self.assertEqual((log.status, log.row_count, log.api_calls, log.target_date), ('success', 1, 1, TODAY))
        self.assertIn('만들 것이 없음', self.call(9, '--after', '07:30'))
        self.assertEqual(CollectLog.objects.count(), 1)                 # 한 일이 없으면 기록하지 않는다
        with self.assertRaises(CommandError):
            self.call(9, '--after', 'x')

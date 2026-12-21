"""Codex 2차 리뷰 B(2026-12-21) 회귀 테스트. TODAY = 2026-12-11(금, 12월 중순), 그 주 = 12/7~12/13.
번호는 2차 리뷰 지적 번호다 (B2-1 ~ B2-4, P2 추가 검증)."""
import json
import threading
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TransactionTestCase
from django.utils import timezone

from accounts.models import UserProfile
from alerts.models import Alert, SpecialEvent
from codes.models import Item
from farming.models import FarmSchedule
from rag import llm

from . import brief, farmlog, locks, plan
from .models import DailyBrief, DailyTodo, FarmLog, MyFarm, PlanItem, WeeklyPlan
from .tests_brief import TODAY, Base

UTC = dt_timezone.utc
LLM_DOWN = llm.LlmError('unavailable', 'x')


def down(farm, day):
    with mock.patch('rag.llm.run_tools', side_effect=LLM_DOWN):
        return brief.generate(farm, day, 'DAILY')


def titles(b):
    return [t.title for t in b.todos.all()]


def handle(b, prefix, state):
    farmlog.set_state(b.todos.get(title__startswith=prefix), state, timezone.now(), b.brief_date)


# ── B2-1 새 특보·새 판매 추천은 지난 기록으로 막지 않는다 ──────────────────────────────────


class NewAlertTest(Base):
    """같은 제목(지역·특보 종류·단계)이 다른 사건으로 다시 나와도 새 대응 할 일이 생겨야 한다 (REQ-AGT-005)."""

    def warn(self, ref, when):
        e = SpecialEvent.objects.create(event_type='WARNING', sido='경상북도', sigungu='안동시', occurred_at=when,
                                        title='안동시 한파주의보 발표', source_url='', source_ref=ref)
        Alert.objects.create(user=self.user, special_event=e)
        return e

    def alert_todos(self, b):
        return [t for t in titles(b) if t.startswith('안동시 한파주의보')]

    def check(self, state):
        self.warn('a:1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))          # 한국 12/11 06시
        first = down(self.farm, TODAY)
        [t1] = self.alert_todos(first)
        handle(first, '안동시 한파주의보', state)
        self.warn('a:2', datetime(2026, 12, 11, 21, 0, tzinfo=UTC))          # 다음 날 다른 특보, 제목 같음
        nxt = down(self.farm, TODAY + timedelta(days=1))
        [t2] = self.alert_todos(nxt)                                         # 새 특보 1건 (지난 특보는 다시 권하지 않는다)
        self.assertNotEqual(t1, t2)
        self.assertIn('12월 12일', t2)

    def test_지난_특보를_끝냈어도_새_특보_대응은_나온다(self):
        self.check('DONE')

    def test_지난_특보를_건너뛰었어도_새_특보_대응은_나온다(self):
        self.check('SKIPPED')

    def test_같은_특보는_다시_권하지_않는다(self):
        self.warn('a:1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        first = down(self.farm, TODAY)
        handle(first, '안동시 한파주의보', 'DONE')
        self.assertEqual(self.alert_todos(down(self.farm, TODAY + timedelta(days=1))), [])

    def test_같은_날_새_특보가_나오면_끝낸_일은_두고_새_대응을_넣는다(self):
        self.warn('a:1', datetime(2026, 12, 10, 21, 0, tzinfo=UTC))
        first = down(self.farm, TODAY)
        handle(first, '안동시 한파주의보', 'DONE')
        self.warn('a:2', datetime(2026, 12, 11, 5, 0, tzinfo=UTC))           # 같은 날 14시 새 특보
        with mock.patch('rag.llm.run_tools', side_effect=LLM_DOWN):
            again = brief.generate(self.farm, TODAY, 'WARNING')
        rows = [(t.title, t.state) for t in again.todos.all() if t.title.startswith('안동시 한파주의보')]
        self.assertEqual([s for _, s in rows], ['DONE', 'OPEN'])
        self.assertIn('14:00', rows[1][0])     # 표시 제목의 발표 시각 (3차 리뷰부터 분 단위)


class NewSaleWeekTest(Base):
    def sale(self, basis, week):
        # tools.sale_recommendation의 실제 반환 모양 (3차 리뷰부터 ref·valid_until 포함. 실제 계산 경로는 tests_review3.SaleSourceTest)
        return [{'title': f'사과 판매 추천 계산 ({basis})', 'source_label': 'l', 'url': '', 'source_type': 'recommendation',
                 'text': 't', 'basis': basis, 'ref': f'sale:{self.apple.item_id}:{week.isoformat()}',
                 'valid_until': week + timedelta(days=27)}]

    def test_새_예측_기준_주의_판매_추천은_지난_완료로_막지_않는다(self):
        with mock.patch('agent.tools.sale_recommendation', return_value=self.sale('12월 7일 주 예측 기준', date(2026, 12, 7))):
            first = down(self.farm, TODAY)
            handle(first, '판매 추천', 'DONE')
            self.assertFalse([t for t in titles(down(self.farm, TODAY + timedelta(days=1))) if t.startswith('판매 추천')])
        with mock.patch('agent.tools.sale_recommendation', return_value=self.sale('12월 14일 주 예측 기준', date(2026, 12, 14))):
            nxt = down(self.farm, date(2026, 12, 14))
        self.assertIn('판매 추천에서 팔 시장과 시기를 확인하세요 (12월 14일 주 예측 기준)', titles(nxt))


# ── B2-3 같은 task_key라고 다른 작업을 막지 않는다 · 순(10일) 기준 재추천 ──────────────────────────


class ScheduleRepeatTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for name in ('꽃솎기', '열매솎기', '관수', '기타 정리'):
            FarmSchedule.objects.create(item=cls.apple, task_name=name, stage='생육과정(주요농작업)',
                                        start_month=11, start_period='상', end_month=1, end_period='하')

    def test_같은_분류의_다른_작업과_기타끼리는_막지_않는다(self):
        first = down(self.farm, TODAY)
        handle(first, '꽃솎기', 'DONE')                    # task_key 꽃솎기 = 열매솎기와 같은 분류
        handle(first, '기타 정리', 'SKIPPED')               # task_key 기타
        nxt = titles(down(self.farm, TODAY + timedelta(days=1)))
        self.assertIn('열매솎기 시기입니다. 작업을 챙기세요', nxt)
        self.assertNotIn('꽃솎기 시기입니다. 작업을 챙기세요', nxt)
        self.assertNotIn('기타 정리 시기입니다. 작업을 챙기세요', nxt)

    def test_끝낸_순과_그다음_순에는_다시_권하지_않고_그_뒤에는_권한다(self):
        first = down(self.farm, TODAY)                     # 12/11 = 12월 중순
        handle(first, '관수', 'DONE')
        self.assertNotIn('관수 시기입니다. 작업을 챙기세요', titles(down(self.farm, TODAY + timedelta(days=1))))
        self.assertNotIn('관수 시기입니다. 작업을 챙기세요', titles(down(self.farm, date(2026, 12, 25))))   # 다음 순(하순)
        self.assertIn('관수 시기입니다. 작업을 챙기세요', titles(down(self.farm, date(2027, 1, 1))))      # 두 칸 뒤(1월 상순)

    def test_다른_기간에_끝낸_같은_이름_작업은_막지_않는다(self):
        FarmLog.objects.create(farm=self.farm, log_date=date(2026, 11, 15), text='관수 시기입니다. 작업을 챙기세요',
                               task_key='기타', result='DONE')           # 11월 중순에 끝냄 → 12월 중순은 새 기간
        self.assertIn('관수 시기입니다. 작업을 챙기세요', titles(down(self.farm, TODAY)))

    def test_주간_기본_계획도_같은_기준(self):
        first = down(self.farm, TODAY)
        handle(first, '꽃솎기', 'SKIPPED')
        down(self.farm, date(2026, 12, 14))                # 다음 주 월요일 (12월 중순)
        items = [i.title for i in PlanItem.objects.filter(plan__week_start=date(2026, 12, 14))]
        self.assertIn('열매솎기 시기입니다. 작업을 챙기세요', items)
        self.assertNotIn('꽃솎기 시기입니다. 작업을 챙기세요', items)


# ── B2-2 계획을 만드는 동안 끝낸 지난 항목을 LLM이 새 항목으로 다시 내도 넣지 않는다 ──────────────


class PlanRaceNewItemTest(Base):
    def setUp(self):
        last = WeeklyPlan.objects.create(farm=self.farm, week_start=date(2026, 11, 30), summary='s', status='OK')
        self.items = {t: PlanItem.objects.create(plan=last, position=n, task_key='기타', title=t, reason='r',
                                                 window_start=date(2026, 12, 1), window_end=date(2026, 12, 6),
                                                 sources=[{'title': 'x'}], carried_count=c)
                      for n, (t, c) in enumerate([('끝낼 일', 0), ('남은 일', 0), ('두 번 넘어온 일', 2)], 1)}
        self.todo = DailyTodo.objects.create(
            brief=DailyBrief.objects.create(farm=self.farm, brief_date=date(2026, 12, 4), status='OK', summary='s',
                                            trigger='DAILY'),
            position=1, title='끝낼 일', reason='r', sources=[{'title': 'x'}], plan_item=self.items['끝낼 일'])

    def run_with(self, state, answer_titles):
        w = {'window_start': '2026-12-11', 'window_end': '2026-12-13', 'reason': '이유', 'sources': [1]}
        answer = json.dumps({'summary': 's', 'items': [{'title': t, **w} for t in answer_titles]}, ensure_ascii=False)

        def during(system, messages, tools, execute, **kw):
            if system == plan.SYSTEM:
                execute('farm_schedule', {})
                if state:
                    farmlog.set_state(DailyTodo.objects.get(pk=self.todo.pk), state, timezone.now(), TODAY)
                return [llm.LlmResult(text=answer, model='m', input_tokens=1, output_tokens=1)], []
            return [llm.LlmResult(text='{"summary": "", "todos": []}', model='m', input_tokens=1, output_tokens=1)], []
        with mock.patch('rag.llm.run_tools', side_effect=during):
            brief.generate(self.farm, TODAY, 'DAILY')
        return [(i.title, i.carried_count) for i in WeeklyPlan.objects.get(week_start=date(2026, 12, 7)).items.all()]

    def test_끝낸_항목을_LLM이_다시_내도_넣지_않는다(self):
        self.assertEqual(self.run_with('DONE', ['끝낼 일', '새 일']), [('남은 일', 1), ('새 일', 0)])
        self.assertEqual((PlanItem.objects.get(pk=self.items['끝낼 일'].pk).state, FarmLog.objects.get().result),
                         ('DONE', 'DONE'))

    def test_건너뛴_항목도(self):
        self.assertEqual(self.run_with('SKIPPED', ['끝낼 일', '새 일']), [('남은 일', 1), ('새 일', 0)])

    def test_계속_아직인_항목은_넘기고_LLM의_같은_제목과_겹치지_않는다(self):
        self.assertEqual(self.run_with(None, ['끝낼 일', '남은 일']), [('끝낼 일', 1), ('남은 일', 1)])

    def test_뺀_뒤_뒤쪽_후보로_7개를_채운다(self):
        got = self.run_with('DONE', ['끝낼 일'] + [f'새 일 {n}' for n in range(1, 9)])
        self.assertEqual(got, [('남은 일', 1)] + [(f'새 일 {n}', 0) for n in range(1, 7)])


# ── P2-5 잠금 대기 초과 API 응답 ──────────────────────────────────


class BusyApiTest(Base):
    def test_오늘_할_일을_만드는_중이면_503_뒤에_다시_부르면_된다(self):
        c = Client()
        c.force_login(self.user)
        url = f'/api/farms/{self.farm.id}/brief'
        with mock.patch('agent.views._today_kst', return_value=TODAY):
            with mock.patch('agent.brief.generate_once', side_effect=locks.Busy('x')):
                res = c.post(url)
            body = res.json()
            self.assertEqual((res.status_code, body['error']['code']), (503, 'SERVICE_UNAVAILABLE'))
            self.assertEqual(set(body['error']), {'code', 'message'})
            self.assertFalse(DailyBrief.objects.exists() or WeeklyPlan.objects.exists())
            with mock.patch('rag.llm.run_tools', side_effect=LLM_DOWN):
                self.assertEqual(c.post(url).status_code, 201)


# ── P2-4 주간 계획 잠금 자체 (MySQL 독립 연결) ──────────────────────────────────


class PlanLockTest(TransactionTestCase):
    def setUp(self):
        if connection.vendor != 'mysql':
            self.skipTest('MySQL GET_LOCK이 필요하다')
        user = get_user_model().objects.create_user('farmer', password='pw12345678')
        UserProfile.objects.create(user=user, sido='경상북도', sigungu='안동시')
        apple = Item.objects.create(at_code='0601', name='사과', category='과실류')
        FarmSchedule.objects.create(item=apple, task_name='전정', stage='생육과정(주요농작업)',
                                    start_month=12, start_period='상', end_month=2, end_period='하')
        self.farm = MyFarm.objects.create(user=user, item=apple, stage='GROWING')
        self.started, self.release = threading.Event(), threading.Event()
        self.calls, self.fail_first = [], False
        guard = threading.Lock()

        def run(system, messages, tools, execute, **kw):
            with guard:
                self.calls.append(system)
                n = len(self.calls)
            if n == 1:                      # 첫 호출: 두 번째 요청이 잠금을 기다릴 때까지 붙잡는다
                self.started.set()
                self.release.wait(10)
                if self.fail_first:
                    raise RuntimeError('첫 요청 실패')
            execute('farm_schedule', {})
            item = {'title': '전정을 하세요', 'reason': 'r', 'sources': [1], 'window_start': '2026-12-12',
                    'window_end': '2026-12-13'}
            return [llm.LlmResult(text=json.dumps({'summary': 's', 'items': [item]}, ensure_ascii=False), model='m',
                                  input_tokens=1, output_tokens=1)], []
        p = mock.patch('rag.llm.run_tools', side_effect=run)
        p.start()
        self.addCleanup(p.stop)

    def race(self, first_day, second_day):
        out, errors = {}, []

        def job(name, day):
            try:
                out[name] = plan.ensure(self.farm, day).id
            except Exception as exc:   # noqa: BLE001
                errors.append(exc)
            finally:
                connection.close()
        a = threading.Thread(target=job, args=('a', first_day))
        a.start()
        self.assertTrue(self.started.wait(10))
        b = threading.Thread(target=job, args=('b', second_day))
        b.start()
        b.join(0.5)                          # b는 잠금을 기다리는 중이어야 한다
        self.assertTrue(b.is_alive())
        self.release.set()
        a.join(15)
        b.join(15)
        return out, errors

    def test_같은_주_다른_날_두_요청이_겹쳐도_계획_LLM은_한_번(self):
        out, errors = self.race(TODAY, TODAY + timedelta(days=1))
        self.assertEqual(errors, [])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(out['a'], out['b'])
        self.assertEqual((WeeklyPlan.objects.count(), PlanItem.objects.count()), (1, 1))

    def test_앞_요청이_실패하면_뒤_요청이_만든다(self):
        self.fail_first = True
        out, errors = self.race(TODAY, TODAY + timedelta(days=1))
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual((WeeklyPlan.objects.count(), PlanItem.objects.count()), (1, 1))
        self.assertEqual(out['b'], WeeklyPlan.objects.get().id)


# ── P2-6 실제 마이그레이션 0004 → 0005 ──────────────────────────────────


class BackfillMigrationTest(TransactionTestCase):
    before = [('agent', '0004_weekly_plan')]
    after = [('agent', '0005_backfill_farm_log')]

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_0005가_예전_체크의_일지를_만든다(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        apps = executor.loader.project_state(self.before + [('farming', '0002_weeklyfarminfo')]).apps
        User = apps.get_model('auth', 'User')
        Item_ = apps.get_model('codes', 'Item')
        Sched = apps.get_model('farming', 'FarmSchedule')
        Farm = apps.get_model('agent', 'MyFarm')
        Brief = apps.get_model('agent', 'DailyBrief')
        Todo = apps.get_model('agent', 'DailyTodo')
        Log = apps.get_model('agent', 'FarmLog')
        user = User.objects.create(username='farmer')
        item = Item_.objects.create(at_code='0601', name='사과', category='과실류')
        Sched.objects.create(item=item, task_name='꽃솎기, 열매솎기', stage='생육과정(주요농작업)',
                             start_month=4, start_period='중', end_month=5, end_period='하')
        farm = Farm.objects.create(user=user, item=item, stage='GROWING')
        b = Brief.objects.create(farm=farm, brief_date=date(2026, 12, 9), status='OK', summary='s', trigger='DAILY')

        def todo(title, done_at=None):
            return Todo.objects.create(brief=b, position=Todo.objects.count() + 1, title=title, reason='r',
                                       sources=[], done_at=done_at, state='DONE' if done_at else 'OPEN')
        late = todo('열매 솎기를 하세요', datetime(2026, 12, 9, 15, 0, tzinfo=UTC))      # 한국 12/10 0시
        night = todo('밑거름을 주세요', datetime(2026, 12, 9, 14, 59, 59, tzinfo=UTC))   # 한국 12/9 23:59:59
        todo('안 한 일')
        kept = todo('이미 일지 있음', datetime(2026, 12, 9, 3, 0, tzinfo=UTC))
        Log.objects.create(farm=farm, todo=kept, log_date=date(2026, 12, 9), text='회원이 고친 글', task_key='기타',
                           result='DONE', source='USER')

        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        rows = {r.todo_id: (r.log_date, r.task_key, r.text, r.source)
                for r in executor.loader.project_state(self.after).apps.get_model('agent', 'FarmLog').objects.all()}
        self.assertEqual(rows[late.id], (date(2026, 12, 10), '열매솎기', '열매 솎기를 하세요', 'AUTO'))
        self.assertEqual(rows[night.id], (date(2026, 12, 9), '시비', '밑거름을 주세요', 'AUTO'))
        self.assertEqual(rows[kept.id], (date(2026, 12, 9), '기타', '회원이 고친 글', 'USER'))
        self.assertEqual(len(rows), 3)

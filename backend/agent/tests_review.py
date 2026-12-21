"""Codex 리뷰 B(2026-12-21) 지적 회귀 테스트. TODAY = 2026-12-11(금), 그 주 = 12/7~12/13.
번호는 리뷰 지적 번호(B-1 ~ B-11)다."""
import importlib
import json
import threading
import time
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest import mock

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import UserProfile
from codes.models import Item
from farming.models import FarmSchedule
from rag import llm

from . import brief, farmlog, locks, plan
from .models import DailyBrief, DailyTodo, FarmLog, MyFarm, PlanItem, WeeklyPlan
from .tests_brief import TODAY, Base, fake_llm

UTC = dt_timezone.utc
EVIDENCE = {n: {'title': f't{n}', 'source_label': 'l', 'url': '', 'source_type': 'farm_schedule'} for n in (1, 2)}
LLM_DOWN = llm.LlmError('unavailable', 'x')


def todo_on(farm, day, title, **kw):
    b, _ = DailyBrief.objects.get_or_create(farm=farm, brief_date=day,
                                            defaults={'status': 'OK', 'summary': 's', 'trigger': 'DAILY'})
    return DailyTodo.objects.create(brief=b, position=b.todos.count() + 1, title=title, reason='r',
                                    sources=[{'title': 'x'}], **kw)


def todo(title, sources):
    return {'title': title, 'reason': '이유', 'sources': sources}


# ── B-1 기존 완료 할 일의 일지 이전 ──────────────────────────────────


class BackfillTest(Base):
    def run_backfill(self):
        """마이그레이션 0005의 forwards를 지금 모델로 돌린다 (실제 0004 → 0005 적용은 tests_review2.BackfillMigrationTest)"""
        before = FarmLog.objects.count()
        importlib.import_module('agent.migrations.0005_backfill_farm_log').forwards(django_apps, None)
        return FarmLog.objects.count() - before

    def test_체크한_할_일만_한국_날짜로_한_번만_일지를_만든다(self):
        # UTC 15:00 = 한국 다음 날 0시, UTC 14:59:59 = 한국 그날 23:59:59
        late = todo_on(self.farm, date(2026, 12, 9), '전정을 시작하세요', state='DONE',
                       done_at=datetime(2026, 12, 9, 15, 0, tzinfo=UTC))
        night = todo_on(self.farm, date(2026, 12, 9), '물을 주세요', state='DONE',
                        done_at=datetime(2026, 12, 9, 14, 59, 59, tzinfo=UTC))
        todo_on(self.farm, date(2026, 12, 9), '안 한 일')
        logged = todo_on(self.farm, date(2026, 12, 9), '이미 일지가 있는 일', state='DONE',
                         done_at=datetime(2026, 12, 9, 3, 0, tzinfo=UTC))
        FarmLog.objects.create(farm=self.farm, todo=logged, log_date=date(2026, 12, 9), text='회원이 고친 글',
                               task_key='기타', result='DONE')
        self.assertEqual(self.run_backfill(), 2)
        self.assertEqual(self.run_backfill(), 0)                          # 다시 돌려도 더 만들지 않는다
        rows = {r.todo_id: (r.log_date, r.task_key, r.text, r.result, r.source, r.farm_id) for r in FarmLog.objects.all()}
        self.assertEqual(rows[late.id], (date(2026, 12, 10), '전정', '전정을 시작하세요', 'DONE', 'AUTO', self.farm.id))
        self.assertEqual(rows[night.id][0], date(2026, 12, 9))
        self.assertEqual(rows[logged.id][2], '회원이 고친 글')             # 있던 일지는 덮어쓰지 않는다
        self.assertEqual(len(rows), 3)

    def test_옮긴_일지가_달력과_최근_일지에_보인다(self):
        todo_on(self.farm, date(2026, 12, 10), '전정을 시작하세요', state='DONE',
                done_at=datetime(2026, 12, 10, 3, 0, tzinfo=UTC))
        self.run_backfill()
        self.assertEqual(farmlog.recent_lines(self.farm, TODAY), ['- 12월 10일: 전정을 시작하세요 (작업: 전정, 했음)'])
        c = Client()
        c.force_login(self.user)
        with mock.patch('agent.views._today_kst', return_value=TODAY):
            days = c.get(f'/api/farms/{self.farm.id}/log').json()['data']['days']
        self.assertEqual(days[0]['done'], [{'title': '전정을 시작하세요', 'task_key': '전정'}])


# ── B-2 근거 번호 자료형 ──────────────────────────────────


class SourceNumsTest(Base):
    def test_목록의_진짜_정수_중_실제_근거만_중복_없이(self):
        cases = [(1, []), (True, []), ([True], []), ('1', []), (None, []), ([], []), ([999], []), ([1, 1], [1]),
                 ([1, True, 999, '2', 2.0, 2], [1, 2])]
        for raw, want in cases:
            self.assertEqual(brief.source_nums(raw, EVIDENCE), want, raw)

    def test_오늘_할_일과_주간_계획_모두_잘못된_근거_항목만_버린다(self):
        data = {'summary': 's', 'todos': [todo('정수 하나', 1), todo('참', [True]), todo('글자', '1'),
                                          todo('없음', None), todo('빈 목록', []), todo('없는 번호', [999]),
                                          todo('섞임', [True, 2]), todo('정상', [1, 1])]}
        _, todos = brief.clean(data, EVIDENCE)
        self.assertEqual([(t['title'], len(t['sources'])) for t in todos], [('섞임', 1), ('정상', 1)])
        w = {'window_start': '2026-12-11', 'window_end': '2026-12-13'}
        _, items = plan.clean({'summary': 's', 'items': [{**todo('참', [True]), **w}, {**todo('정상', [2]), **w}]},
                              EVIDENCE, TODAY)
        self.assertEqual([i['title'] for i in items], ['정상'])

    def test_정상인_빈_목록과_구조가_틀린_답을_구분한다(self):
        self.assertEqual(brief.clean({'summary': '', 'todos': []}, EVIDENCE), (brief.NO_TODO, []))
        self.assertIsNone(brief.clean({'summary': 's', 'todos': {'title': 'x'}}, EVIDENCE))
        with fake_llm({'summary': 's', 'todos': 1}):
            b = brief.generate(self.farm, TODAY, 'DAILY')        # 500이 아니라 기본 할 일
        self.assertEqual(b.status, 'FALLBACK')


# ── B-3 FALLBACK이 건너뛴 일을 다시 권하지 않는다 ──────────────────────────────────


class FallbackHandledTest(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        FarmSchedule.objects.create(item=cls.apple, task_name='관수', stage='생육과정(주요농작업)',
                                    start_month=12, start_period='상', end_month=12, end_period='하')

    def down(self, day):
        with mock.patch('rag.llm.run_tools', side_effect=LLM_DOWN):
            return brief.generate(self.farm, day, 'DAILY')

    def titles(self, b):
        return [t.title for t in b.todos.all()]

    def check(self, state):
        first = self.down(TODAY)
        self.assertEqual(self.titles(first), ['전정 시기입니다. 작업을 챙기세요', '관수 시기입니다. 작업을 챙기세요'])
        farmlog.set_state(first.todos.get(title__startswith='전정'), state, timezone.now(), TODAY)
        nxt = self.down(TODAY + timedelta(days=1))
        self.assertEqual(self.titles(nxt), ['관수 시기입니다. 작업을 챙기세요'])   # 다른 작업은 막지 않는다
        return nxt

    def test_건너뛴_다음_날_또_LLM이_실패해도_다시_권하지_않는다(self):
        self.check('SKIPPED')

    def test_끝낸_다음_날도_다시_권하지_않는다(self):
        self.check('DONE')

    def test_다음_주_기본_계획에도_다시_넣지_않는다(self):
        self.check('SKIPPED')
        self.down(date(2026, 12, 14))                                 # 다음 주 월요일 (14일 안)
        p = WeeklyPlan.objects.get(week_start=date(2026, 12, 14))
        self.assertEqual([i.title for i in p.items.all()], ['관수 시기입니다. 작업을 챙기세요'])

    def test_건너뛴_순의_두_칸_뒤에는_다시_권한다(self):
        # 2차 리뷰 B2-3에서 정책을 14일 → 순(10일) 단위로 바꿨다: 12/11(중순)에 건너뛰면 하순까지 막고 1월 상순에 다시 권한다
        self.check('SKIPPED')
        self.assertNotIn('전정 시기입니다. 작업을 챙기세요', self.titles(self.down(date(2026, 12, 25))))
        self.assertIn('전정 시기입니다. 작업을 챙기세요', self.titles(self.down(date(2027, 1, 1))))


# ── B-5 같은 답 안의 같은 제목 ──────────────────────────────────


class DedupeTest(Base):
    def test_오늘_할_일_답_안의_같은_제목은_한_번만_그리고_뒤쪽_후보로_5개를_채운다(self):
        yesterday = todo_on(self.farm, TODAY - timedelta(days=1), '넘어온 일')
        answer = {'summary': 's', 'todos': [todo('같은 일', [1]), todo('같은 일', [1]), todo('넘어온 일', [1])] +
                  [todo(f'새 일 {n}', [1]) for n in range(1, 6)]}
        with fake_llm(answer):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        self.assertEqual([t.title for t in b.todos.all()], ['넘어온 일', '같은 일', '새 일 1', '새 일 2', '새 일 3'])
        self.assertEqual(b.todos.get(title='넘어온 일').carried_from, yesterday)
        with fake_llm(answer):
            b = brief.generate(self.farm, TODAY, 'DAILY')               # 같은 날 다시 만들어도 중복 없음
        self.assertEqual(len(set(t.title for t in b.todos.all())), b.todos.count())

    def test_주간_계획_답_안의_같은_제목과_계획_항목과_같은_오늘_할_일(self):
        w = {'window_start': '2026-12-11', 'window_end': '2026-12-13'}
        plan_answer = {'summary': 's', 'items': [{**todo('전정을 하세요', [1]), **w}, {**todo('전정을 하세요', [1]), **w}]}
        with fake_llm({'summary': 's', 'todos': [todo('전정을 하세요', [1])]}, plan_answer=plan_answer):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        self.assertEqual(PlanItem.objects.count(), 1)
        self.assertEqual([(t.title, t.plan_item_id is not None) for t in b.todos.all()], [('전정을 하세요', True)])


# ── B-9 계획을 만드는 동안 끝낸 지난 항목 ──────────────────────────────────


class CarryRaceTest(Base):
    def setUp(self):
        last = WeeklyPlan.objects.create(farm=self.farm, week_start=date(2026, 11, 30), summary='s', status='OK')
        self.items = {title: PlanItem.objects.create(plan=last, position=n, task_key='기타', title=title, reason='r',
                                                     window_start=date(2026, 12, 1), window_end=date(2026, 12, 6),
                                                     sources=[{'title': 'x'}], carried_count=count)
                      for n, (title, count) in enumerate([('끝낼 일', 0), ('남은 일', 0), ('두 번 넘어온 일', 2)], 1)}
        self.todo = todo_on(self.farm, date(2026, 12, 4), '끝낼 일', plan_item=self.items['끝낼 일'])

    def run_with(self, state):
        answer = json.dumps({'summary': 's', 'items': []})

        def during(system, messages, tools, execute, **kw):
            if system == plan.SYSTEM:      # 계획 LLM을 기다리는 동안 회원이 지난 일을 체크한다
                farmlog.set_state(DailyTodo.objects.get(pk=self.todo.pk), state, timezone.now(), TODAY)
            return [llm.LlmResult(text=answer if system == plan.SYSTEM else '{"summary": "", "todos": []}',
                                  model='m', input_tokens=1, output_tokens=1)], []
        with mock.patch('rag.llm.run_tools', side_effect=during):
            brief.generate(self.farm, TODAY, 'DAILY')
        new = WeeklyPlan.objects.get(week_start=date(2026, 12, 7))
        return {i.title: i.state for i in PlanItem.objects.filter(plan__week_start=date(2026, 11, 30))}, new

    def check(self, state):
        old, new = self.run_with(state)
        self.assertEqual(old, {'끝낼 일': state, '남은 일': 'CARRIED', '두 번 넘어온 일': 'CARRIED'})
        self.assertEqual([(i.title, i.carried_count) for i in new.items.all()], [('남은 일', 1)])   # 최대 2회 유지
        self.assertEqual(FarmLog.objects.get().result, state)

    def test_LLM_중에_끝낸_항목은_넘기지_않는다(self):
        self.check('DONE')

    def test_LLM_중에_건너뛴_항목도_넘기지_않는다(self):
        self.check('SKIPPED')


# ── B-7 달력 month 경계값 ──────────────────────────────────


class MonthParamTest(Base):
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)
        p = mock.patch('agent.views._today_kst', return_value=date(2027, 3, 1))
        p.start()
        self.addCleanup(p.stop)

    def get(self, month):
        return self.client.get(f'/api/farms/{self.farm.id}/log', {'month': month})

    def test_잘못된_달은_400(self):
        for bad in ('0000-01', '9999-12', '1999-12', '2101-01', '2026-00', '2026-13', '2026-1', 'abcd-ef', '2026-12-01'):
            res = self.get(bad)
            self.assertEqual((res.status_code, res.json()['error']['code']), (400, 'VALIDATION_ERROR'), bad)

    def test_연말과_윤년_2월(self):
        todo_on(self.farm, date(2026, 12, 31), '12월 마지막 날')
        todo_on(self.farm, date(2027, 1, 1), '1월 첫날')
        self.assertEqual([d['date'] for d in self.get('2026-12').json()['data']['days']], ['2026-12-31'])
        self.assertEqual([d['date'] for d in self.get('2027-01').json()['data']['days']], ['2027-01-01'])
        todo_on(self.farm, date(2024, 2, 29), '윤일')
        self.assertEqual([d['date'] for d in self.get('2024-02').json()['data']['days']], ['2024-02-29'])
        self.assertEqual(self.client.get(f'/api/farms/{self.farm.id}/log').json()['data']['month'], '2027-03')


# ── B-8 쿼리 수 ──────────────────────────────────


class QueryCountTest(Base):
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)
        p = mock.patch('agent.views._today_kst', return_value=TODAY)
        p.start()
        self.addCleanup(p.stop)

    def add_farm(self, n):
        item = Item.objects.create(at_code=f'9{n:03d}', name=f'품목{n}', category='과실류')
        farm = self.farm if n == 0 else MyFarm.objects.create(user=self.user, item=item, stage='GROWING')
        p = WeeklyPlan.objects.create(farm=farm, week_start=date(2026, 12, 7), summary='s', status='OK')
        pi = PlanItem.objects.create(plan=p, position=1, task_key='기타', title='계획 일', reason='r',
                                     window_start=TODAY, window_end=TODAY, sources=[])
        prev = todo_on(farm, TODAY - timedelta(days=1), '어제 일')
        todo_on(farm, TODAY, '어제 일', carried_from=prev, carry_count=1)
        todo_on(farm, TODAY, '계획 일', plan_item=pi)

    def count(self, url):
        self.client.get(url)                     # 세션·로그인 쿼리를 한 번 데운다
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(ctx)

    def test_오늘_할_일_조회는_내_농사_수와_상관없이_같다(self):
        self.add_farm(0)
        one = self.count('/api/briefs/today')
        for n in range(1, 5):
            self.add_farm(n)
        self.assertEqual(self.count('/api/briefs/today'), one)

    def test_달력_조회는_기록_수와_상관없이_같다(self):
        url = f'/api/farms/{self.farm.id}/log'
        todo_on(self.farm, TODAY - timedelta(days=2), '하나')
        one = self.count(url)
        for n in range(6):
            todo_on(self.farm, TODAY - timedelta(days=n % 3 + 1), f'일 {n}')
            FarmLog.objects.create(farm=self.farm, log_date=TODAY - timedelta(days=n), text=f'한 일 {n}',
                                   task_key='기타', result='DONE')
        self.assertEqual(self.count(url), one)


# ── B-10 최근 14일 ──────────────────────────────────


class RecentDaysTest(Base):
    def log(self, day, text):
        FarmLog.objects.create(farm=self.farm, log_date=day, text=text, task_key='기타', result='DONE')

    def test_오늘_포함_14일만(self):
        today = date(2027, 1, 5)
        self.log(today, '오늘')
        self.log(today - timedelta(days=13), '13일 전')        # 2026-12-23: 해를 넘는다
        self.log(today - timedelta(days=14), '14일 전')
        texts = [line.split(': ', 1)[1].split(' (')[0] for line in farmlog.recent_lines(self.farm, today)]
        self.assertEqual(texts, ['오늘', '13일 전'])


# ── B-11 체크 시각과 일지 날짜 ──────────────────────────────────


class MidnightTest(Base):
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)

    def check_at(self, utc, want):
        t = todo_on(self.farm, want - timedelta(days=1), '전정을 시작하세요')
        with mock.patch('agent.views.timezone.now', return_value=utc):
            data = self.client.patch(f'/api/todos/{t.id}', {'state': 'DONE'}, 'application/json').json()['data']
        log = FarmLog.objects.get(todo=t)
        self.assertEqual(log.log_date, want)
        self.assertEqual(datetime.fromisoformat(data['done_at']).date(), want)   # 응답의 한국 시각과 같은 날

    def test_한국_자정_전후(self):
        self.check_at(datetime(2026, 12, 13, 14, 59, 59, tzinfo=UTC), date(2026, 12, 13))   # 일요일 23:59:59
        self.check_at(datetime(2026, 12, 13, 15, 0, 0, tzinfo=UTC), date(2026, 12, 14))     # 월요일 0시
        self.check_at(datetime(2026, 12, 31, 15, 0, 0, tzinfo=UTC), date(2027, 1, 1))


# ── 권한 (리뷰 3절 P1) ──────────────────────────────────


class AccessTest(Base):
    def test_남의_계획_일지_할_일은_404_비로그인은_401(self):
        t = todo_on(self.farm, TODAY, '전정을 시작하세요')
        other = Client()
        other.force_login(self.other)
        for url in (f'/api/farms/{self.farm.id}/plan', f'/api/farms/{self.farm.id}/log'):
            self.assertEqual(other.get(url).status_code, 404, url)
            self.assertEqual(Client().get(url).status_code, 401, url)
        for state in ('DONE', 'SKIPPED', 'POSTPONED'):
            self.assertEqual(other.patch(f'/api/todos/{t.id}', {'state': state}, 'application/json').status_code, 404)
        self.assertEqual(DailyTodo.objects.get(pk=t.pk).state, 'OPEN')
        self.assertFalse(FarmLog.objects.exists())


# ── B-4 동시 생성 (MySQL 이름 잠금: 진짜 DB 연결 두 개로 확인) ──────────────────────────────────

NEW_TODO = {'summary': 's', 'todos': [{'title': '새 일을 하세요', 'reason': '이유', 'sources': [1]}]}


class ConcurrentCreateTest(TransactionTestCase):
    """두 스레드 = 두 DB 연결. 가짜 LLM이 0.5초 걸리는 동안 다른 요청이 들어온다."""

    def setUp(self):
        if connection.vendor != 'mysql':
            self.skipTest('MySQL GET_LOCK이 필요하다')
        User = get_user_model()
        self.user = User.objects.create_user('farmer', password='pw12345678')
        UserProfile.objects.create(user=self.user, sido='경상북도', sigungu='안동시')
        apple = Item.objects.create(at_code='0601', name='사과', category='과실류')
        FarmSchedule.objects.create(item=apple, task_name='전정', stage='생육과정(주요농작업)',
                                    start_month=12, start_period='상', end_month=2, end_period='하')
        self.farm = MyFarm.objects.create(user=self.user, item=apple, stage='GROWING')
        self.calls = {'plan': 0, 'brief': 0}
        guard = threading.Lock()

        def run(system, messages, tools, execute, **kw):
            kind = 'plan' if system == plan.SYSTEM else 'brief'
            with guard:
                self.calls[kind] += 1
            execute('farm_schedule', {})
            time.sleep(0.5)
            reply = {'summary': 's', 'items': []} if kind == 'plan' else NEW_TODO
            return [llm.LlmResult(text=json.dumps(reply, ensure_ascii=False), model='m', input_tokens=1,
                                  output_tokens=1)], [('farm_schedule', {})]
        p = mock.patch('rag.llm.run_tools', side_effect=run)
        p.start()
        self.addCleanup(p.stop)

    def together(self, *jobs):
        results, errors = [None] * len(jobs), []

        def wrap(n, job):
            try:
                results[n] = job()
            except Exception as exc:     # noqa: BLE001 — 스레드 안 예외를 테스트로 넘긴다
                errors.append(exc)
            finally:
                connection.close()
        threads = [threading.Thread(target=wrap, args=(n, j)) for n, j in enumerate(jobs)]
        for t in threads:
            t.start()
            time.sleep(0.05)
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        return results

    def post(self):
        c = Client()
        c.force_login(self.user)
        with mock.patch('agent.views._today_kst', return_value=TODAY):
            return c.post(f'/api/farms/{self.farm.id}/brief').status_code

    def test_처음_만들기_두_번이_겹쳐도_LLM은_한_번씩_계획과_할_일은_한_건(self):
        codes = self.together(self.post, self.post)
        self.assertEqual(sorted(codes), [200, 201])
        self.assertEqual(self.calls, {'plan': 1, 'brief': 1})
        self.assertEqual((DailyBrief.objects.count(), WeeklyPlan.objects.count()), (1, 1))
        self.assertEqual(DailyTodo.objects.count(), 1)

    def test_아침_배치와_홈_첫_요청이_겹쳐도_한_번(self):
        now = timezone.now()
        batch = lambda: brief.run_daily(TODAY, now - timedelta(hours=1), now)   # noqa: E731
        counts, code = self.together(batch, self.post)
        self.assertEqual(self.calls, {'plan': 1, 'brief': 1})
        self.assertEqual(DailyBrief.objects.count(), 1)
        self.assertEqual(counts['made'] + (code == 201), 1)

    def test_만들다_실패하면_잠금이_풀려_다시_만들_수_있다(self):
        with mock.patch('agent.brief.generate', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                brief.generate_once(self.farm, TODAY, lambda current: 'DAILY')
        got = self.together(lambda: brief.generate_once(self.farm, TODAY, lambda current: 'DAILY')[1])
        self.assertEqual(got, [True])

    def test_앞_요청이_오래_잡고_있으면_Busy(self):
        def hold():
            with locks.named('test:hold'):
                time.sleep(1.5)

        def wait_short():
            try:
                with locks.named('test:hold', wait=1):
                    return 'got'
            except locks.Busy:
                return 'busy'
        self.assertEqual(self.together(hold, wait_short), [None, 'busy'])

    def test_일부러_다시_만들기는_그대로(self):
        brief.generate_once(self.farm, TODAY, lambda current: 'DAILY')
        brief.generate_once(self.farm, TODAY, lambda current: 'WARNING')     # 특보 재생성 같은 의도적 재생성
        self.assertEqual(self.calls['brief'], 2)
        self.assertEqual(DailyBrief.objects.get().trigger, 'WARNING')

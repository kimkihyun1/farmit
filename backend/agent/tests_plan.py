"""주간 계획 (2026-12-21, REQ-AGT-011). LLM은 tests_brief.fake_llm으로 바꾼다. TODAY = 2026-12-11(금), 그 주 = 12/7~12/13."""
from datetime import date, timedelta
from unittest import mock

from django.test import Client

from rag import llm
from rag.dose_filter import DOSE_TOKEN

from . import brief, farmlog, plan
from .models import DailyBrief, DailyTodo, PlanItem, WeeklyPlan
from .tests_brief import TODAY, Base, fake_llm

YESTERDAY = TODAY - timedelta(days=1)
NO_TODO = {'summary': '', 'todos': []}


def item(title, start='2026-12-11', end='2026-12-13', sources=(1,), reason='이유'):
    return {'title': title, 'reason': reason, 'sources': list(sources), 'window_start': start, 'window_end': end}


class CleanTest(Base):
    def test_근거와_날짜가_맞는_항목만_남기고_약제_사용량을_가린다(self):
        evidence = {1: {'title': 't', 'source_label': 'l', 'url': '', 'source_type': 'farm_schedule'}}
        data = {'summary': '이번 주', 'items': [
            item('맞는 일', reason='만코제브 수화제를 500배로 희석해 뿌립니다.'),
            item('오늘 하루만', '2026-12-11', '2026-12-11'),
            item('지난 날짜', '2026-12-10', '2026-12-12'),
            item('다음 주까지', '2026-12-12', '2026-12-14'),
            item('끝이 시작보다 앞', '2026-12-13', '2026-12-12'),
            item('날짜 형식 틀림', '12월 12일', '2026-12-13'),
            item('근거 없음', sources=()),
            item('없는 근거 번호', sources=(9,))]}
        summary, items = plan.clean(data, evidence, TODAY)
        self.assertEqual(summary, '이번 주')
        self.assertEqual([(i['title'], i['window_start'], i['window_end']) for i in items],
                         [('맞는 일', date(2026, 12, 11), date(2026, 12, 13)),
                          ('오늘 하루만', date(2026, 12, 11), date(2026, 12, 11))])
        self.assertIn(DOSE_TOKEN, items[0]['reason'])
        self.assertIsNone(plan.clean({'summary': 'x'}, evidence, TODAY))


class EnsureTest(Base):
    def make(self, plan_answer, answer=NO_TODO, today=TODAY):
        with fake_llm(answer, plan_answer=plan_answer) as run:
            b = brief.generate(self.farm, today, 'DAILY')
        return b, run

    def test_주_1회만_만들고_잘못된_날짜는_저장하지_않는다(self):
        self.make({'summary': '이번 주 계획', 'items': [item('전정을 하세요'), item('지난 일', '2026-12-08', '2026-12-09')]})
        p = WeeklyPlan.objects.get()
        self.assertEqual((p.week_start, p.status, p.summary, p.model), (date(2026, 12, 7), 'OK', '이번 주 계획', 'claude-haiku-5-5'))
        self.assertEqual([(i.title, i.task_key, i.window_end) for i in p.items.all()],
                         [('전정을 하세요', '전정', date(2026, 12, 13))])
        _, run = self.make({'summary': '바뀐 계획', 'items': []})
        self.assertEqual(run.call_count, 1)          # 같은 주 다시 만들면 계획은 그대로, 오늘 할 일 LLM만
        self.assertEqual(WeeklyPlan.objects.get().summary, '이번 주 계획')
        self.assertTrue(all(i.window_start >= TODAY and i.window_end <= date(2026, 12, 13) for i in PlanItem.objects.all()))

    def test_LLM이_실패하면_농작업일정으로_계획하고_홈에_할_일이_나온다(self):
        with mock.patch('rag.llm.run_tools', side_effect=llm.LlmError('unavailable', 'x')):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        p = WeeklyPlan.objects.get()
        self.assertEqual((p.status, p.summary, p.input_tokens), ('FALLBACK', plan.FALLBACK_SUMMARY, 0))
        [i] = p.items.all()
        self.assertEqual((i.title, i.window_start, i.window_end, len(i.sources)),
                         ('전정 시기입니다. 작업을 챙기세요', TODAY, date(2026, 12, 13), 1))
        self.assertEqual([(t.title, t.plan_item_id) for t in b.todos.all()], [('전정 시기입니다. 작업을 챙기세요', i.id)])

    def test_형식이_틀린_답도_FALLBACK(self):
        self.make('죄송합니다')
        self.assertEqual(WeeklyPlan.objects.get().status, 'FALLBACK')

    def test_오늘_window에_든_항목을_먼저_넣고_LLM에_알린다(self):
        answer = {'summary': 's', 'todos': [{'title': '새 일을 하세요', 'reason': 'r', 'sources': [1]},
                                            {'title': '전정을 하세요', 'reason': 'r', 'sources': [1]}]}
        b, run = self.make({'summary': 's', 'items': [item('전정을 하세요'), item('내일 일', '2026-12-12', '2026-12-13')]},
                           answer)
        self.assertEqual([(t.title, t.plan_item is not None) for t in b.todos.select_related('plan_item')],
                         [('전정을 하세요', True), ('새 일을 하세요', False)])
        daily_question = run.call_args_list[-1].args[1][0]['content']
        self.assertIn('이번 주 계획에서 오늘 넣은 일 (이미 목록에 있음): 전정을 하세요', daily_question)
        b, _ = self.make({'summary': 'x', 'items': []}, answer)          # 같은 날 다시 만들어도 한 번만
        self.assertEqual(b.todos.filter(plan_item__isnull=False).count(), 1)

    def test_새_할_일이_없고_계획만_있으면_없다고_하지_않는다(self):
        b, _ = self.make({'summary': 's', 'items': [item('전정을 하세요')]})
        self.assertEqual(b.summary, brief.PLANNED_SUMMARY)

    def test_체크하면_계획_항목도_끝냄_되돌리면_할_예정(self):
        b, _ = self.make({'summary': 's', 'items': [item('전정을 하세요')]})
        todo = b.todos.get()
        farmlog.set_state(todo, 'DONE', None, TODAY)
        self.assertEqual(PlanItem.objects.get().state, 'DONE')
        farmlog.set_state(todo, 'OPEN', None, TODAY)
        self.assertEqual(PlanItem.objects.get().state, 'PLANNED')


class WindowCarryTest(Base):
    def setUp(self):
        self.plan = WeeklyPlan.objects.create(farm=self.farm, week_start=date(2026, 12, 7), summary='s', status='OK')
        self.old = DailyBrief.objects.create(farm=self.farm, brief_date=YESTERDAY, status='OK', summary='s', trigger='DAILY')

    def planned(self, title, start, end, todo_state='OPEN', carry_count=0):
        """계획 항목과 그것으로 만든 어제 할 일."""
        i = PlanItem.objects.create(plan=self.plan, position=PlanItem.objects.count() + 1, task_key='기타', title=title,
                                    reason='r', sources=[{'title': 'x'}], window_start=start, window_end=end)
        DailyTodo.objects.create(brief=self.old, position=i.position, title=title, reason='r', sources=[{'title': 'x'}],
                                 state=todo_state, carry_count=carry_count, plan_item=i)
        return i

    def test_window에_여유가_있으면_넘기고_지났으면_넘기지_않는다(self):
        # 제목에 날짜가 박혀 있어도 계획 항목은 window로 정한다
        self.planned('내일 비 오기 전에 약을 치세요', date(2026, 12, 10), date(2026, 12, 12))
        self.planned('어제까지 할 일', date(2026, 12, 7), date(2026, 12, 10))
        self.planned('미룬 일', date(2026, 12, 9), date(2026, 12, 10), todo_state='POSTPONED')
        self.assertEqual([t.title for t in farmlog.to_carry(self.farm, TODAY)], ['내일 비 오기 전에 약을 치세요'])
        with fake_llm(NO_TODO):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        [t] = b.todos.select_related('plan_item')
        self.assertEqual((t.title, t.carry_count, t.plan_item.title), ('내일 비 오기 전에 약을 치세요', 1, '내일 비 오기 전에 약을 치세요'))

    def test_window가_지나_못_끝낸_항목은_다음_주_계획_맨_앞으로(self):
        late = self.planned('어제까지 할 일', date(2026, 12, 7), date(2026, 12, 10))
        done = self.planned('끝낸 일', date(2026, 12, 7), date(2026, 12, 10), todo_state='DONE')
        done.state = 'DONE'
        done.save()
        old = self.planned('두 번 넘어온 일', date(2026, 12, 7), date(2026, 12, 10))
        PlanItem.objects.filter(pk=old.pk).update(carried_count=plan.MAX_WEEK_CARRY)
        monday = date(2026, 12, 14)
        with fake_llm(NO_TODO, plan_answer={'summary': '', 'items': [item('어제까지 할 일', '2026-12-14', '2026-12-15')]}) as run:
            brief.generate(self.farm, monday, 'DAILY')
        new = WeeklyPlan.objects.get(week_start=monday)
        self.assertEqual([(i.title, i.carried_count, i.window_start, i.window_end) for i in new.items.all()],
                         [('어제까지 할 일', 1, monday, date(2026, 12, 20))])    # LLM이 같은 일을 내도 한 번만
        self.assertEqual(new.summary, plan.CARRIED_SUMMARY)
        late.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual((late.state, old.state), ('CARRIED', 'CARRIED'))
        plan_question = run.call_args_list[0].args[1][0]['content']
        self.assertIn('계획 가능 기간: 2026-12-14 ~ 2026-12-20', plan_question)
        self.assertIn('- 끝낸 일 (끝냄)', plan_question)
        self.assertIn('지난주에서 넘어온 일 (이미 계획에 있음): 어제까지 할 일', plan_question)

    def test_오늘_할_일로_넘어온_일을_계획_질문에_알린다(self):
        DailyTodo.objects.create(brief=self.old, position=1, title='못 한 일', reason='r', sources=[{'title': 'x'}])
        with fake_llm(NO_TODO) as run:
            brief.generate(self.farm, TODAY + timedelta(days=3), 'DAILY')     # 다음 주 월요일
        self.assertIn('오늘 할 일로 넘어온 일 (이미 할 일에 있음): 못 한 일', run.call_args_list[0].args[1][0]['content'])


class PlanApiTest(Base):
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)

    def test_없으면_null_있으면_항목과_window(self):
        with mock.patch('agent.views._today_kst', return_value=TODAY):
            url = f'/api/farms/{self.farm.id}/plan'
            self.assertIsNone(self.client.get(url).json()['data']['plan'])
            with fake_llm(NO_TODO, plan_answer={'summary': '이번 주', 'items': [item('전정을 하세요')]}):
                self.client.post(f'/api/farms/{self.farm.id}/brief')
            data = self.client.get(url).json()['data']['plan']
            todo = self.client.get('/api/briefs/today').json()['data'][0]['brief']['todos'][0]
        self.assertEqual((data['week_start'], data['week_end'], data['summary']), ('2026-12-07', '2026-12-13', '이번 주'))
        self.assertEqual([(i['title'], i['window_start'], i['window_end'], i['state']) for i in data['items']],
                         [('전정을 하세요', '2026-12-11', '2026-12-13', 'PLANNED')])
        self.assertEqual(todo['window_end'], '2026-12-13')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

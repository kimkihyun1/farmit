"""농사 일지와 할 일 이월 (2026-12-21, REQ-AGT-004·010). LLM은 tests_brief.fake_llm으로 바꾼다."""
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest import mock

from django.test import Client
from django.utils import timezone

from rag import llm

from . import brief, farmlog
from .models import DailyBrief, DailyTodo, FarmLog
from .tests_brief import TODAY, Base, fake_llm

YESTERDAY = TODAY - timedelta(days=1)
NEW = {'summary': 's', 'todos': [{'title': '새 일을 하세요', 'reason': '이유', 'sources': [1]}]}


class TaskKeyTest(Base):
    def test_농작업일정_이름_작업_묶음_기타_순으로_맞춘다(self):
        rows = [{'task_name': '꽃솎기, 열매솎기', 'kind': '농작업'}, {'task_name': '개화기', 'kind': '생육 단계'}]
        self.assertEqual(farmlog.task_key('열매 솎기를 시작하세요', rows), '열매솎기')
        self.assertEqual(farmlog.task_key('밑거름을 주세요', rows), '시비')
        self.assertEqual(farmlog.task_key('개화기 날씨를 살펴보세요', rows), '기타')     # 생육 단계는 작업이 아니다

    def test_날짜가_박힌_제목(self):
        for title in ['12월 7주 판매 계획을 세우세요', '12월 7일 주 판매 계획을 확인하세요', '12 월 20일까지 출하하세요',
                      '오늘 관수하세요', '내일 비 오기 전에 약을 치세요', '이번 주 안에 전정하세요']:
            self.assertTrue(farmlog.dated(title), title)
        for title in ['다음 달 정지·전정 준비를 시작하세요', '땅이 얼기 전에 과원에 관수하세요', '지면 1m까지 감싸 주세요']:
            self.assertFalse(farmlog.dated(title), title)


class CarryTest(Base):
    def yesterday(self, *todos):
        """어제 묶음에 (제목, 상태, 넘어온 횟수) 할 일을 만든다."""
        old = DailyBrief.objects.create(farm=self.farm, brief_date=YESTERDAY, status='OK', summary='s', trigger='DAILY')
        return [DailyTodo.objects.create(brief=old, position=i, title=t, reason='어제 이유', sources=[{'title': 'x'}],
                                         state=state, carry_count=n,
                                         done_at=timezone.now() if state == 'DONE' else None)
                for i, (t, state, n) in enumerate(todos, 1)]

    def make(self, answer=NEW):
        with fake_llm(answer):
            return brief.generate(self.farm, TODAY, 'DAILY')

    def rows(self, b):
        return [(t.title, t.state, t.carry_count, farmlog.prompt(t)) for t in b.todos.select_related('carried_from')]

    def test_못_한_일은_오늘_맨_앞으로_넘기고_끝낸_일과_건너뛴_일은_넘기지_않는다(self):
        self.yesterday(('끝낸 일', 'DONE', 0), ('건너뛴 일', 'SKIPPED', 0), ('못 한 일', 'OPEN', 0))
        b = self.make()
        self.assertEqual(self.rows(b), [('못 한 일', 'OPEN', 1, 'ASK_DONE'), ('새 일을 하세요', 'OPEN', 0, None)])
        self.assertEqual(b.todos.first().reason, '어제 이유')

    def test_다시_만들어도_두_번_넘기지_않고_LLM이_같은_일을_내도_한_번만(self):
        self.yesterday(('못 한 일', 'OPEN', 0))
        self.make()
        b = self.make({'summary': 's', 'todos': [{'title': '못 한 일', 'reason': 'r', 'sources': [1]}]})
        self.assertEqual(self.rows(b), [('못 한 일', 'OPEN', 1, 'ASK_DONE')])

    def test_새_할_일이_없어도_넘어온_일이_있으면_없다고_하지_않는다(self):
        self.yesterday(('못 한 일', 'OPEN', 0))
        b = self.make({'summary': '', 'todos': []})
        self.assertEqual((b.summary, [t.title for t in b.todos.all()]), (brief.CARRIED_SUMMARY, ['못 한 일']))

    def test_LLM이_실패해도_넘어온_일은_나온다(self):
        self.yesterday(('못 한 일', 'OPEN', 0))
        with mock.patch('rag.llm.run_tools', side_effect=llm.LlmError('unavailable', 'x')):
            b = brief.generate(self.farm, TODAY, 'DAILY')
        self.assertEqual(b.status, 'FALLBACK')
        self.assertEqual([t.title for t in b.todos.all()], ['못 한 일', '전정 시기입니다. 작업을 챙기세요'])

    def test_두_번_넘어오면_묻고_미룸을_고른_일은_묻지_않고_세_번_넘어온_일은_더_넘기지_않는다(self):
        self.yesterday(('한 번 넘어온 일', 'OPEN', 1), ('미룬 일', 'POSTPONED', 3), ('오래된 일', 'OPEN', 3))
        self.assertEqual(self.rows(self.make()), [('한 번 넘어온 일', 'OPEN', 2, 'CONFIRM'), ('미룬 일', 'OPEN', 4, None),
                                                  ('새 일을 하세요', 'OPEN', 0, None)])

    def test_날짜가_박힌_일은_넘기지_않고_미룬_일은_넘긴다(self):
        self.yesterday(('12월 7주 판매 추천 시장에 파는 계획을 세우세요', 'OPEN', 0),
                       ('내일 비 오기 전에 약을 치세요', 'OPEN', 0),
                       ('12월 7일 주 판매 계획을 확인하세요', 'POSTPONED', 0),
                       ('다음 달 전정 준비를 시작하세요', 'OPEN', 0))
        self.assertEqual([r[0] for r in self.rows(self.make())],
                         ['12월 7일 주 판매 계획을 확인하세요', '다음 달 전정 준비를 시작하세요', '새 일을 하세요'])

    def test_가장_최근_지난_날에서_넘긴다(self):
        old = DailyBrief.objects.create(farm=self.farm, brief_date=TODAY - timedelta(days=5), status='OK',
                                        summary='s', trigger='DAILY')
        DailyTodo.objects.create(brief=old, position=1, title='며칠 전 일', reason='r')
        self.assertEqual(self.rows(self.make())[0][:3], ('며칠 전 일', 'OPEN', 1))


class TodoStateApiTest(Base):
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)
        patcher = mock.patch('agent.views._today_kst', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        # 체크 API는 지금 시각 하나에서 한국 날짜를 계산한다 (B-11). TODAY 한낮(한국 12시 = UTC 3시)으로 고정
        now = mock.patch('agent.views.timezone.now', return_value=datetime(2026, 12, 11, 3, 0, tzinfo=dt_timezone.utc))
        now.start()
        self.addCleanup(now.stop)
        b = DailyBrief.objects.create(farm=self.farm, brief_date=TODAY, status='OK', summary='s', trigger='DAILY')
        self.todo = DailyTodo.objects.create(brief=b, position=1, title='전정을 시작하세요', reason='r', sources=[{'title': 'x'}])
        self.url = f'/api/todos/{self.todo.id}'

    def patch(self, body):
        return self.client.patch(self.url, body, 'application/json')

    def test_체크하면_일지에_작업_이름과_남고_취소하면_지운다(self):
        data = self.patch({'done': True}).json()['data']
        self.assertEqual((data['done'], data['state'], data['carry_count'], data['prompt']), (True, 'DONE', 0, None))
        log = FarmLog.objects.get()
        self.assertEqual((log.farm, log.log_date, log.task_key, log.text, log.result, log.source, log.todo),
                         (self.farm, TODAY, '전정', '전정을 시작하세요', 'DONE', 'AUTO', self.todo))
        self.patch({'done': True})
        self.assertEqual(FarmLog.objects.count(), 1)                    # 두 번 체크해도 한 건
        data = self.patch({'done': False}).json()['data']
        self.assertEqual((data['done'], data['state']), (False, 'OPEN'))
        self.assertFalse(FarmLog.objects.exists())

    def test_건너뛰면_일지에_건너뜀_미루면_기록하지_않는다(self):
        data = self.patch({'state': 'SKIPPED'}).json()['data']
        self.assertEqual((data['state'], data['done']), ('SKIPPED', False))
        self.assertEqual(FarmLog.objects.get().result, 'SKIPPED')
        self.assertEqual(self.patch({'state': 'POSTPONED'}).json()['data']['state'], 'POSTPONED')
        self.assertFalse(FarmLog.objects.exists())

    def test_잘못된_본문은_400(self):
        self.assertEqual(self.patch({}).status_code, 400)
        self.assertEqual(self.patch({'state': 'LATER'}).status_code, 400)

    def test_오늘_할_일_조회에_상태와_물을_것이_온다(self):
        old = DailyBrief.objects.create(farm=self.farm, brief_date=YESTERDAY, status='OK', summary='s', trigger='DAILY')
        prev = DailyTodo.objects.create(brief=old, position=1, title='못 한 일', reason='r')
        DailyTodo.objects.create(brief=self.todo.brief, position=2, title='못 한 일', reason='r',
                                 carried_from=prev, carry_count=1)
        todos = self.client.get('/api/briefs/today').json()['data'][0]['brief']['todos']
        self.assertEqual([(t['state'], t['carry_count'], t['prompt']) for t in todos],
                         [('OPEN', 0, None), ('OPEN', 1, 'ASK_DONE')])


class LogCalendarTest(Base):
    """농사 일지 달력 GET /api/farms/{id}/log (REQ-AGT-012). TODAY = 2026-12-11."""
    def setUp(self):
        self.client = Client()
        self.client.force_login(self.user)
        patcher = mock.patch('agent.views._today_kst', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def todo(self, day, title, state='OPEN', carried_from=None):
        b, _ = DailyBrief.objects.get_or_create(farm=self.farm, brief_date=day,
                                                defaults={'status': 'OK', 'summary': 's', 'trigger': 'DAILY'})
        return DailyTodo.objects.create(brief=b, position=b.todos.count() + 1, title=title, reason='r',
                                        sources=[{'title': 'x'}], state=state, carried_from=carried_from,
                                        carry_count=1 if carried_from else 0)

    def get(self, month=None):
        res = self.client.get(f'/api/farms/{self.farm.id}/log', {'month': month} if month else {})
        return res.status_code, res.json()

    def test_날짜별로_했음_건너뜀_못_한_일_오늘은_아직(self):
        missed = self.todo(YESTERDAY, '못 한 일')
        self.todo(TODAY, '못 한 일', carried_from=missed)
        self.todo(YESTERDAY, '미룬 일', state='POSTPONED')
        done = self.todo(YESTERDAY, '끝낸 일')
        farmlog.set_state(done, 'DONE', timezone.now(), YESTERDAY)
        skipped = self.todo(TODAY, '건너뛴 일')
        farmlog.set_state(skipped, 'SKIPPED', None, TODAY)
        self.todo(TODAY, '오늘 할 일')
        self.todo(TODAY + timedelta(days=1), '내일 일')            # 오늘 뒤의 할 일은 보이지 않는다
        status, body = self.get()
        self.assertEqual((status, body['data']['month'], body['meta']['today']), (200, '2026-12', '2026-12-11'))
        days = {d['date']: d for d in body['data']['days']}
        self.assertEqual(list(days), ['2026-12-10', '2026-12-11'])
        y, t = days['2026-12-10'], days['2026-12-11']
        self.assertEqual(y['done'], [{'title': '끝낸 일', 'task_key': '기타'}])
        self.assertEqual(y['missed'], [{'title': '못 한 일', 'state': 'OPEN', 'carried': True},
                                       {'title': '미룬 일', 'state': 'POSTPONED', 'carried': False}])
        self.assertEqual((t['skipped'], t['missed']), ([{'title': '건너뛴 일', 'task_key': '기타'}], []))
        self.assertEqual([o['title'] for o in t['open']], ['못 한 일', '오늘 할 일'])

    def test_달_범위와_형식(self):
        self.todo(date(2026, 11, 30), '지난달 일')
        self.assertEqual(self.get()[1]['data']['days'], [])
        self.assertEqual([d['date'] for d in self.get('2026-11')[1]['data']['days']], ['2026-11-30'])
        for bad in ('2026-13', '2026-1', 'abc'):
            self.assertEqual(self.get(bad)[0], 400, bad)

    def test_남의_것은_404(self):
        self.client.force_login(self.other)
        self.assertEqual(self.get()[0], 404)

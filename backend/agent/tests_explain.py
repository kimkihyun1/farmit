"""할 일 방법 설명 (K67: REQ-AGT-006). 검색·LLM·용어 풀이는 가짜로 바꾼다."""
from unittest import mock

from django.core.cache import cache
from django.test import Client, override_settings

from chat.models import ChatMessage, ChatSession
from chat.prompts import NOT_FOUND
from rag import llm
from rag.dose_filter import DOSE_TOKEN
from rag.store import StoreUnavailable

from . import explain
from .models import DailyBrief, DailyTodo
from .tests_brief import TODAY, Base

EVIDENCE = [
    {'n': 1, 'title': '사과 전정 방법', 'source_label': '농촌진흥청 농업기술길잡이', 'url': '', 'source_type': 'guide',
     'text': '도장지를 먼저 자르고 주지 끝을 세운다.'},
    {'n': 2, 'title': '사과 전정 뒤 관리', 'source_label': '농촌진흥청 농사로', 'url': 'http://example.com/2',
     'source_type': 'nongsaro_tech', 'text': '자른 면에 도포제를 바른다.'},
]
SCHEDULE_SOURCE = {'title': '사과 농작업일정', 'source_label': '농촌진흥청 농사로 농작업일정', 'url': '',
                   'source_type': 'farm_schedule'}


def result(text):
    return llm.LlmResult(text=text, model='claude-haiku-5-5', input_tokens=100, output_tokens=40, cache_read_tokens=50)


def glossary(word):
    known = {'도장지': '웃자란 가지'}
    return {'term': word, 'found': word in known, **({'definition': known[word], 'source': '농업용어사전', 'url': '',
                                                     'license': '공공누리 제1유형'} if word in known else {})}


class ExplainBase(Base):
    def setUp(self):
        cache.clear()
        self.brief = DailyBrief.objects.create(farm=self.farm, brief_date=TODAY, status='OK', summary='요약',
                                               trigger='DAILY')
        self.todo = DailyTodo.objects.create(brief=self.brief, position=1, title='전정을 시작하세요',
                                             reason='전정 시기입니다.', sources=[SCHEDULE_SOURCE])
        for target, value in (('rag.retrieve.search', {'return_value': EVIDENCE}),
                              ('farming.glossary.lookup', {'side_effect': glossary})):
            p = mock.patch(target, **value)
            setattr(self, target.rsplit('.', 1)[1], p.start())
            self.addCleanup(p.stop)

    def llm(self, data):
        p = mock.patch('rag.llm.complete_json', return_value=(data, [result('{}')]))
        self.addCleanup(p.stop)
        return p.start()


class ExplainTest(ExplainBase):
    def test_근거만_출처로_남기고_없는_번호와_약제_사용량을_지운다(self):
        self.llm({'steps': '1. 도장지를 먼저 자릅니다.[근거 1][근거 9]\n2. 만코제브 수화제를 500배로 희석해 바릅니다.[근거 2]',
                  'terms': ['도장지', '주지', '없는말', 3]})
        data, usage = explain.explain(self.todo)
        self.assertEqual(len(usage), 1)
        self.assertNotIn('[근거 9]', data['explanation'])
        self.assertNotIn('500배', data['explanation'])
        self.assertIn(DOSE_TOKEN, data['explanation'])
        self.assertEqual([s['n'] for s in data['sources']], [1, 2])
        self.assertNotIn('text', data['sources'][0])
        # 용어: 설명에 있고 용어 풀이에서 찾은 것만 (주지·없는말은 설명에 없거나 사전에 없다)
        self.assertEqual(data['terms'], [{'term': '도장지', 'definition': '웃자란 가지', 'source': '농업용어사전', 'url': ''}])
        # 내 농사 품목의 자료만 찾는다
        self.assertEqual(self.search.call_args.kwargs['crop'], '사과')

    def test_자료가_없으면_LLM을_부르지_않는다(self):
        self.search.return_value = []
        called = self.llm({'steps': '1. 지어낸 방법'})
        data, usage = explain.explain(self.todo)
        self.assertEqual((data['explanation'], data['sources'], usage), (None, [], []))
        self.assertIn(NOT_FOUND, data['message'])
        called.assert_not_called()

    def test_근거를_인용하지_않은_설명은_보여_주지_않는다(self):
        for answer in ({'steps': '1. 근거 없이 쓴 방법입니다.'}, {'steps': ''}, None):
            self.llm(answer)
            data, usage = explain.explain(self.todo)
            self.assertIsNone(data['explanation'])
            self.assertIn(NOT_FOUND, data['message'])
            self.assertEqual(len(usage), 1)   # LLM은 불렀다 (한도를 쓴다)

    def test_판매_할_일은_검색하지_않고_판매_추천을_안내한다(self):
        self.todo.sources = [{**SCHEDULE_SOURCE, 'source_type': 'recommendation'}]
        data, usage = explain.explain(self.todo)
        self.assertEqual((data['explanation'], data['message'], usage), (None, explain.SALE_NOTICE, []))
        self.search.assert_not_called()


@override_settings(LLM_DAILY_LIMIT=2)
class ExplainApiTest(ExplainBase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.user)
        self.url = f'/api/todos/{self.todo.id}/explain'

    def used(self):
        return ChatMessage.objects.filter(session__user=self.user, role='user').count()

    def test_설명하면_한도를_쓰고_기록을_남기며_다시_누르면_저장한_것을_준다(self):
        called = self.llm({'steps': '1. 도장지를 먼저 자릅니다.[근거 1]', 'terms': ['도장지']})
        res = self.client.post(self.url)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual((body['data']['todo_id'], body['data']['cached'], body['meta']['remaining_today']),
                         (self.todo.id, False, 1))
        self.assertEqual(body['data']['explanation'], '1. 도장지를 먼저 자릅니다.[근거 1]')
        session = ChatSession.objects.get(user=self.user)
        self.assertEqual(session.title, '[할 일 설명] 사과: 전정을 시작하세요')
        answer = session.messages.get(role='assistant')
        self.assertEqual((answer.intent, answer.input_tokens, answer.output_tokens), ('재배', 150, 40))

        again = self.client.post(self.url).json()
        self.assertEqual((again['data']['cached'], again['meta']['remaining_today']), (True, 1))
        self.assertEqual(again['data']['explanation'], body['data']['explanation'])
        self.assertEqual((called.call_count, self.used()), (1, 1))

    def test_자료가_없거나_실패하면_한도를_돌려준다(self):
        self.search.return_value = []
        res = self.client.post(self.url)
        self.assertEqual((res.status_code, res.json()['meta']['remaining_today'], self.used()), (200, 2, 0))
        self.assertIsNone(res.json()['data']['explanation'])

        self.search.side_effect = StoreUnavailable('down')
        self.assertEqual(self.client.post(self.url).json()['error']['code'], 'SERVICE_UNAVAILABLE')
        self.search.side_effect = None
        self.search.return_value = EVIDENCE
        for kind, status, code in (('timeout', 504, 'UPSTREAM_TIMEOUT'), ('unavailable', 502, 'UPSTREAM_ERROR')):
            with mock.patch('rag.llm.complete_json', side_effect=llm.LlmError(kind, 'x')):
                res = self.client.post(self.url)
            self.assertEqual((res.status_code, res.json()['error']['code']), (status, code))
        self.assertEqual(self.used(), 0)

    def test_한도를_넘으면_429(self):
        self.llm({'steps': '1. 도장지를 먼저 자릅니다.[근거 1]'})
        session = ChatSession.objects.create(user=self.user, title='q')
        for _ in range(2):
            ChatMessage.objects.create(session=session, role='user', content='q')
        res = self.client.post(self.url)
        self.assertEqual((res.status_code, res.json()['error']['code']), (429, 'CHAT_DAILY_LIMIT'))
        self.assertIn('Retry-After', res)

    def test_로그인이_필요하고_남의_할_일은_404(self):
        self.assertEqual(Client().post(self.url).status_code, 401)
        other = Client()
        other.force_login(self.other)
        self.assertEqual(other.post(self.url).status_code, 404)
        self.assertEqual(self.client.post('/api/todos/999999/explain').status_code, 404)

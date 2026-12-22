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
        self.llm({'relevant': [1, 2], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1][근거 9]\n2. 만코제브 수화제를 500배로 희석해 바릅니다.[근거 2]',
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

    # ── 2026-12-13 Codex 리뷰: 근거 관련성, 불필요한 농약 안내 ──
    def todo_of(self, title, reason):
        return DailyTodo.objects.create(brief=self.brief, position=2, title=title, reason=reason, sources=[SCHEDULE_SOURCE])

    def test_할_일과_무관한_근거뿐이면_방법을_만들지_않는다(self):
        """밑거름 할 일 + 우박 피해 문서만 → LLM을 부르지 않고 자료 없음 안내. 검색은 이유가 아니라 작업 이름으로 한다"""
        self.search.return_value = [{**EVIDENCE[0], 'title': '사과 우박 피해 관리',
                                     'text': '우박 피해를 받은 열매는 솎아 내고 나무 세력을 회복시킨다.'}]
        called = self.llm({'steps': '1. 밑거름을 줍니다.[근거 1]'})
        data, usage = explain.explain(self.todo_of('밑거름을 주세요', '우박 피해 뒤 나무 세력을 회복해야 합니다.'))
        self.assertEqual((data['explanation'], data['sources'], usage), (None, [], []))
        self.assertIn(NOT_FOUND, data['message'])
        called.assert_not_called()
        self.assertNotIn('우박', self.search.call_args.args[0])
        self.assertEqual(self.search.call_args.kwargs['queries'], ['사과 밑거름을 주세요'])

    def test_관수_할_일은_관련_근거의_단계만_남기고_농약_안내_단계를_뺀다(self):
        self.search.return_value = [
            {**EVIDENCE[0], 'title': '사과 관수 방법', 'text': '점적 관수는 흙이 마르기 전에 조금씩 자주 준다.'},
            {**EVIDENCE[1], 'title': '사과 탄저병 방제', 'text': '탄저병은 등록 약제를 뿌린다.'}]
        called = self.llm({'relevant': [1], 'steps': '1. 흙이 마르기 전에 물을 줍니다.[근거 1]\n2. 농약은 등록된 사용 기준을 확인하세요.[근거 1]\n'
                                    '3. 탄저병 약을 뿌립니다.[근거 2]\n4. 물을 준 뒤 흙을 덮습니다.\n5. 조금씩 자주 줍니다.[근거 1]'})
        data, _ = explain.explain(self.todo_of('관수를 하세요', '비가 오지 않아 흙이 말랐습니다.'))
        # 2: 약제와 관계없는 일의 농약 안내, 3: 할 일과 무관한 근거(LLM에 주지 않았다), 4: 근거 번호 없음 → 뺀다. 번호는 다시 매긴다
        self.assertEqual(data['explanation'], '1. 흙이 마르기 전에 물을 줍니다.[근거 1]\n2. 조금씩 자주 줍니다.[근거 1]')
        self.assertEqual([s['n'] for s in data['sources']], [1])
        self.assertNotIn('탄저병', called.call_args.args[1])
        self.assertEqual(data['disclaimer'], explain.DISCLAIMER)   # 공통 면책 문구는 그대로

    def test_약제_할_일은_사용_기준_안내와_사용량_치환을_유지한다(self):
        self.search.return_value = [{**EVIDENCE[0], 'title': '사과 탄저병 방제', 'text': '탄저병 약제는 비 오기 전에 살포한다.'}]
        self.llm({'relevant': [1], 'steps': '1. 만코제브 수화제를 500배로 희석해 살포합니다.[근거 1]\n2. 농약은 등록된 사용 기준을 확인하세요.[근거 1]'})
        data, _ = explain.explain(self.todo_of('탄저병 약제를 살포하세요', '비 예보가 있습니다.'))
        self.assertIn(DOSE_TOKEN, data['explanation'])
        self.assertNotIn('500배', data['explanation'])
        self.assertIn('2. 농약은 등록된 사용 기준을 확인하세요.[근거 1]', data['explanation'])

    def test_LLM이_할_일을_다루지_않는다고_본_근거로_쓴_단계는_뺀다(self):
        """같은 호출에서 받은 relevant(할 일의 방법이 실제로 적힌 근거 번호)에 든 근거만 인용할 수 있다"""
        steps = '1. 도장지를 먼저 자릅니다.[근거 1]\n2. 자른 면에 도포제를 바릅니다.[근거 2]'
        self.llm({'relevant': [1], 'steps': steps})
        data, _ = explain.explain(self.todo)
        self.assertEqual(data['explanation'], '1. 도장지를 먼저 자릅니다.[근거 1]')
        self.assertEqual([s['n'] for s in data['sources']], [1])
        for relevant in ([], None, '1', [9], [True], 'missing'):   # 관련 근거가 없거나 형식이 틀리면 설명하지 않는다
            self.llm({'steps': steps} if relevant == 'missing' else {'relevant': relevant, 'steps': steps})
            data, usage = explain.explain(self.todo)
            self.assertIsNone(data['explanation'], relevant)
            self.assertIn(NOT_FOUND, data['message'])
            self.assertEqual(len(usage), 1)

    def test_농가_사례_출처는_방법_설명의_근거로_쓰지_않는다(self):
        """현장애로기술사례·현장기술지원은 특정 농가의 상담이라 일반 방법의 근거로 쓰지 않는다. 그것뿐이면 자료 없음"""
        case = [{**EVIDENCE[0], 'n': 1, 'source_type': 'fieldqna', 'title': '사과 전정 문의'},
                {**EVIDENCE[1], 'n': 2, 'source_type': 'fieldtech', 'title': '사과 전정 현장기술지원'}]
        self.search.return_value = case
        called = self.llm({'relevant': [1], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1]'})
        data, usage = explain.explain(self.todo)
        self.assertEqual((data['explanation'], usage), (None, []))
        self.assertIn(NOT_FOUND, data['message'])
        called.assert_not_called()
        # 섞여 있으면 농가 사례만 빼고 LLM에 준다. 빠진 만큼 채울 수 있게 넉넉히 찾는다
        self.search.return_value = case + [{**EVIDENCE[0], 'n': 3}]
        self.llm({'relevant': [3], 'steps': '1. 도장지를 먼저 자릅니다.[근거 3]\n2. 농가 사례 내용입니다.[근거 1]'})
        data, _ = explain.explain(self.todo)
        self.assertEqual(data['explanation'], '1. 도장지를 먼저 자릅니다.[근거 3]')
        self.assertEqual([s['n'] for s in data['sources']], [3])
        self.assertGreater(self.search.call_args.kwargs['size'], explain.EVIDENCE_SIZE)

    def test_판매_할_일은_검색하지_않고_판매_추천을_안내한다(self):
        self.todo.sources = [{**SCHEDULE_SOURCE, 'source_type': 'recommendation'}]
        data, usage = explain.explain(self.todo)
        self.assertEqual((data['explanation'], data['message'], usage), (None, explain.SALE_NOTICE, []))
        self.search.assert_not_called()

    # ── 2026-12-13 Codex 2차 리뷰: 근거를 자르는 순서, 띄어쓰기, 농약 안내 ──
    WATER = [{**EVIDENCE[0], 'title': '사과 관수 방법', 'text': '점적 관수는 흙이 마르기 전에 조금씩 자주 준다.'}]

    def test_relevant_document_after_sixth_result(self):
        """할 일을 다루는 근거를 먼저 고른 뒤 6개로 자른다: 7번째에 있는 밑거름 자료를 쓴다. 번호는 검색 결과의 번호 그대로"""
        hail = [{**EVIDENCE[0], 'n': n, 'title': '사과 우박 피해 관리', 'text': '우박 피해를 받은 열매는 솎아 낸다.'} for n in range(1, 7)]
        self.search.return_value = hail + [{**EVIDENCE[0], 'n': 7, 'title': '사과 밑거름 방법', 'text': '밑거름은 땅이 얼기 전에 준다.'}]
        called = self.llm({'relevant': [7], 'steps': '1. 땅이 얼기 전에 밑거름을 줍니다.[근거 7]\n2. 우박 이야기.[근거 1]'})
        data, _ = explain.explain(self.todo_of('밑거름을 주세요', '수확이 끝났습니다.'))
        self.assertEqual(data['explanation'], '1. 땅이 얼기 전에 밑거름을 줍니다.[근거 7]')
        self.assertEqual([(s['n'], s['title']) for s in data['sources']], [(7, '사과 밑거름 방법')])
        self.assertIn('[근거 7]', called.call_args.args[1])
        self.assertNotIn('우박', called.call_args.args[1])
        # 관련 근거가 많아도 LLM에는 6개까지만 준다
        self.search.return_value = [{**EVIDENCE[0], 'n': n, 'title': '사과 밑거름 방법', 'text': '밑거름'} for n in range(1, 9)]
        called = self.llm({'relevant': [1], 'steps': '1. 밑거름을 줍니다.[근거 1]'})
        explain.explain(self.todo_of('밑거름을 주세요', '수확이 끝났습니다.'))
        self.assertEqual(called.call_args.args[1].count('[근거 '), explain.EVIDENCE_SIZE)

    def test_task_keyword_ignores_spacing(self):
        for title, text in (('열매솎기를 하세요', '열매 솎기는 꽃이 진 뒤에 한다.'), ('꽃 솎기를 하세요', '꽃솎기는 일찍 할수록 좋다.'),
                            ('밑거름을 주세요', '밑 거름은 땅이 얼기 전에 준다.')):
            self.search.return_value = [{**EVIDENCE[0], 'title': '사과 과원 관리', 'text': text}]
            self.llm({'relevant': [1], 'steps': '1. 근거대로 합니다.[근거 1]'})
            data, _ = explain.explain(self.todo_of(title, '시기입니다.'))
            self.assertEqual(data['explanation'], '1. 근거대로 합니다.[근거 1]', title)

    def test_generic_pesticide_notice_is_removed_and_steps_renumbered(self):
        self.search.return_value = self.WATER
        self.llm({'relevant': [1], 'steps': '1. 물을 주세요.[근거 1]\n2. 등록된 사용 기준을 확인하세요.[근거 1]\n'
                                    '3. 물을 준 뒤 살핍니다. 등록된 사용 기준을 확인하세요.[근거 1]'})
        data, _ = explain.explain(self.todo_of('관수를 하세요', '흙이 말랐습니다.'))
        self.assertEqual(data['explanation'], '1. 물을 주세요.[근거 1]\n2. 물을 준 뒤 살핍니다.[근거 1]')
        # 남는 단계가 없으면 자료 없음
        self.llm({'relevant': [1], 'steps': '1. 등록된 사용 기준을 확인하세요.[근거 1]'})
        data, _ = explain.explain(self.todo_of('관수를 하세요', '흙이 말랐습니다.'))
        self.assertIsNone(data['explanation'])
        self.assertIn(NOT_FOUND, data['message'])

    def test_pesticide_in_reason_does_not_change_task(self):
        self.search.return_value = self.WATER
        self.llm({'relevant': [1], 'steps': '1. 물을 주세요.[근거 1]\n2. 농약은 등록된 사용 기준을 확인하세요.[근거 1]'})
        data, _ = explain.explain(self.todo_of('관수하세요', '약제 살포 전입니다'))
        self.assertEqual(data['explanation'], '1. 물을 주세요.[근거 1]')

    def test_actual_pesticide_task_preserves_notice(self):
        self.search.return_value = [{**EVIDENCE[0], 'title': '사과 탄저병 방제', 'text': '탄저병은 비 오기 전에 약을 뿌린다.'}]
        steps = '1. 비 오기 전에 뿌립니다.[근거 1]\n2. 등록된 사용 기준을 확인하세요.[근거 1]'
        self.llm({'relevant': [1], 'steps': steps})
        data, _ = explain.explain(self.todo_of('탄저병 약을 뿌리세요', '비 예보가 있습니다.'))
        self.assertEqual(data['explanation'], steps)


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
        called = self.llm({'relevant': [1], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1]', 'terms': ['도장지']})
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

    def test_설명이_없으면_안내_문장을_기록한다(self):
        self.llm({'steps': ''})
        body = self.client.post(self.url).json()
        self.assertIsNone(body['data']['explanation'])
        answer = ChatMessage.objects.get(session__user=self.user, role='assistant')
        self.assertEqual((answer.content, answer.intent, answer.sources), (body['data']['message'], '재배', []))

    def test_설명을_만드는_사이_대화를_지우면_사용량만_남긴다(self):
        def erase_then_answer(*args, **kwargs):
            ChatSession.objects.get(user=self.user).erase()
            return {'relevant': [1], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1]'}, [result('{}')]
        self.llm(None).side_effect = erase_then_answer
        body = self.client.post(self.url).json()
        self.assertEqual((body['data']['explanation'], body['meta']['remaining_today']), ('1. 도장지를 먼저 자릅니다.[근거 1]', 1))
        messages = ChatMessage.objects.filter(session__user=self.user).order_by('id')
        self.assertEqual([(m.content, m.sources) for m in messages], [('', []), ('', [])])
        self.assertEqual((messages[1].input_tokens, messages[1].output_tokens), (150, 40))

    def test_설명을_만드는_사이_탈퇴하면_기록하지_않는다(self):
        def withdraw_then_answer(*args, **kwargs):
            type(self.user).objects.filter(pk=self.user.pk).delete()
            return {'relevant': [1], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1]'}, [result('{}')]
        self.llm(None).side_effect = withdraw_then_answer
        self.assertEqual(self.client.post(self.url).status_code, 200)
        self.assertFalse(ChatSession.objects.exists() or ChatMessage.objects.exists())

    def test_대화를_지워도_할_일_설명은_다시_볼_수_있다(self):
        """설명 캐시(하루)는 할 일에 딸린 것이라 채팅 대화를 지워도 남고, 다시 볼 때 한도를 쓰지 않는다"""
        called = self.llm({'relevant': [1], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1]'})
        self.client.post(self.url)
        ChatSession.objects.get(user=self.user).erase()
        again = self.client.post(self.url).json()
        self.assertEqual((again['data']['cached'], again['meta']['remaining_today']), (True, 1))
        self.assertEqual(called.call_count, 1)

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
        self.llm({'relevant': [1], 'steps': '1. 도장지를 먼저 자릅니다.[근거 1]'})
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

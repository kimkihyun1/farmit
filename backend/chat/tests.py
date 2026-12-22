"""채팅 API 테스트 (Y13 → K67 에이전트, REQ-CHT-001~005, 008~010, REQ-AGT-009, REQ-NFR-002, 008).

Claude·ES·임베딩은 부르지 않는다: rag.llm의 stream_tools(에이전트)·complete·stream(사진), rag.retrieve.search를 가짜로 바꾼다.
에이전트 대역 agent()는 정해 둔 도구를 실제로 실행한다. 그래서 도구 함수(chat/agent_tools.py)와 근거 번호 매기기는 진짜 코드가 돈다.
"""
import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import UserProfile
from chat import agent_tools
from chat import prompts as P
from chat import service
from chat.models import ChatMessage, ChatSession
from codes.models import Item
from rag.dose_filter import DOSE_TOKEN
from rag.llm import LlmError, LlmResult

URL = '/api/chat/messages'


def sse(res):
    """SSE 본문 → [(event, data)]"""
    body = b''.join(res.streaming_content).decode()
    out = []
    for block in body.strip().split('\n\n'):
        lines = dict(line.split(': ', 1) for line in block.split('\n'))
        out.append((lines['event'], json.loads(lines['data'])))
    return out


def result(text='', inp=10, out=5):
    return LlmResult(text=text, model='claude-haiku-5-5', input_tokens=inp, output_tokens=out, latency_ms=3)


def stream_of(text):
    def gen(system, messages, max_tokens=2048, model=None):
        for ch in [text[i:i + 7] for i in range(0, len(text), 7)]:
            yield 'delta', ch
        yield 'done', result(text, 100, 50)
    return gen


def _chunks(text):
    return [text[i:i + 7] for i in range(0, len(text), 7)]


class agent:
    """rag.llm.stream_tools 대역. calls의 도구를 한 응답에서 부른 것처럼 실제로 실행한 뒤 text를 조각으로 낸다.

    calls: [(도구 이름, 입력)]. 비우면 도구 없이 바로 text를 답한다
    pre: 도구를 부르는 응답에 섞인 머리말
    실행 뒤: .content = LLM에 보낸 사용자 메시지, .results = 도구가 LLM에 돌려준 글 목록
    """

    def __init__(self, calls=(), text='', pre=''):
        self.calls, self.text, self.pre = list(calls), text, pre
        self.content, self.results = None, []

    def __call__(self, system, messages, tools, execute, **kw):
        self.content = messages[0]['content']
        if self.calls:
            for ch in _chunks(self.pre):
                yield 'delta', ch
            yield 'round', result(self.pre), len(self.calls)
            for name, inp in self.calls:
                yield 'tool', name, inp
                try:
                    self.results.append(execute(name, inp))
                except Exception:   # 진짜 stream_tools처럼 도구 실패는 모델에게 돌려주고 계속한다
                    self.results.append('이 도구는 지금 쓸 수 없습니다.')
                yield 'tool_done', name, inp
        for ch in _chunks(self.text):
            yield 'delta', ch
        yield 'round', result(self.text, 100, 50), 0


def search(query='사과 탄저병', topic='병해충', crop='사과'):
    return 'search_docs', {'query': query, 'topic': topic, **({'crop': crop} if crop else {})}


def sale(**inp):
    return 'sale_recommendation', inp


def price(**inp):
    return 'price_history', inp


EVIDENCE = [
    {'n': 1, 'title': '사과 탄저병 (병)', 'source_label': 'NCPMS', 'source_type': 'ncpms_pest', 'url': '',
     'text': '열매에 둥근 갈색 반점', 'chunk_id': 'a:0', 'doc_id': 'a'},
    {'n': 2, 'title': '사과 갈색무늬병 (병)', 'source_label': 'NCPMS', 'source_type': 'ncpms_pest', 'url': '',
     'text': '잎에 갈색 무늬', 'chunk_id': 'b:0', 'doc_id': 'b'},
]
ANSWER = '탄저병일 수 있습니다.[근거 1]\n'
FAKE_RECOMMEND = (200, {'forecast_available': True, 'results': [{
    'rank': 1, 'market_id': '340101', 'market_name': '천안', 'target_week': '2026-11-16', 'pred_price': 3000.0, 'lower80': 2800.0,
    'upper80': 3200.0, 'net_won': 1500000, 'net_low_won': 1400000, 'net_high_won': 1600000,
    'transport_won': 0, 'storage_won': 0, 'is_closed': False, 'closed_dates': [], 'holiday_notice': None}]},
    {'volume_kg': 500.0, 'base_week': '2026-11-16', 'costs': {'transport_applied': False}})


class ChatBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('farmer', password='pw12345678!')
        UserProfile.objects.create(user=cls.user, sido='충남', sigungu='천안시')
        cls.other = User.objects.create_user('other', password='pw12345678!')
        UserProfile.objects.create(user=cls.other, sido='충남', sigungu='천안시')
        cls.apple = Item.objects.create(at_code='0601', name='사과', category='과일', is_forecast=True)
        cls.pear = Item.objects.create(at_code='0602', name='배', category='과일')

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.client.force_login(self.user)
        p1 = mock.patch('rag.llm.complete')
        p2 = mock.patch('rag.llm.stream')
        p3 = mock.patch('rag.retrieve.search', return_value=EVIDENCE)
        p4 = mock.patch('rag.llm.stream_tools', side_effect=agent())   # 기본: 도구 없이 빈 답 (진짜 LLM을 부르지 않게)
        self.complete, self.stream, self.search, self.agent = p1.start(), p2.start(), p3.start(), p4.start()
        for p in (p1, p2, p3, p4):
            self.addCleanup(p.stop)

    def ask(self, message, **extra):
        return self.client.post(URL, {'message': message, **extra}, format='json')

    def use(self, calls=(), text='', pre=''):
        """에이전트가 calls의 도구를 부르고 text로 답하게 한다. 대역을 돌려준다 (.content·.results를 볼 수 있다)."""
        fake = agent(calls, text, pre)
        self.agent.side_effect = fake
        return fake


class AnswerFlowTests(ChatBase):
    def test_question_returns_intent_answer_and_cited_sources_only(self):
        """REQ-CHT-001·003: 역할과 답변, 인용된 근거만 출처로. 근거에 없는 번호는 지운다"""
        self.use([search()], '탄저병일 수 있습니다.[근거 1][근거 9]\n잎 무늬는 다른 병입니다.[근거 2]\n')
        res = self.ask('사과 열매에 둥근 반점이 생겨요', item_id=self.apple.item_id)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res['Content-Type'].startswith('text/event-stream'))
        ev = sse(res)
        names = [e for e, _ in ev]
        self.assertEqual(names[0], 'session')
        # REQ-CHT-006: 질문 즉시 진행 상태, 도구를 부를 때와 답을 쓰기 전에도
        self.assertEqual([d['step'] for e, d in ev if e == 'status'], ['think', 'search', 'answer'])
        self.assertEqual(dict(ev)['intent'], {'intent': '병해충', 'intent_label': '병해충 상담'})
        self.assertLess(names.index('intent'), names.index('delta'))
        done = dict(ev)['done']
        self.assertNotIn('[근거 9]', done['answer'])
        self.assertEqual([s['n'] for s in done['sources']], [1, 2])
        self.assertEqual(dict(ev)['sources']['sources'], done['sources'])
        self.assertTrue(done['answer'].endswith(P.DISCLAIMER))  # REQ-CHT-005 면책 문구
        streamed = ''.join(d['text'] for e, d in ev if e == 'delta')
        self.assertNotIn('[근거 9]', streamed)
        msg = ChatMessage.objects.get(pk=done['message_id'])
        self.assertEqual((msg.role, msg.intent, msg.input_tokens, msg.output_tokens), ('assistant', '병해충', 110, 55))
        self.assertIsNotNone(msg.latency_ms)

    def test_dose_sentence_is_replaced_even_while_streaming(self):
        """REQ-CHT-005: 약제 사용량 문장은 "[사용량: 등록 기준 확인]"으로 (스트리밍 중에도 숫자가 나오지 않게)"""
        self.use([search()], '베노밀 수화제를 물 20L당 20g 희석해 살포합니다.[근거 1]\n')
        ev = sse(self.ask('탄저병 약은 얼마나 타요?', item_id=self.apple.item_id))
        streamed = ''.join(d['text'] for e, d in ev if e == 'delta')
        self.assertIn(DOSE_TOKEN, streamed)
        self.assertNotIn('20g', streamed)
        self.assertIn(DOSE_TOKEN, dict(ev)['done']['answer'])

    def test_out_of_scope_rule_answers_without_llm(self):
        """REQ-CHT-004: 정해 둔 범위 밖 말은 LLM 호출 없이 안내"""
        ev = sse(self.ask('귀농 보조금 신청 방법 알려줘'))
        self.agent.assert_not_called()
        done = dict(ev)['done']
        self.assertEqual((done['intent'], done['answer'], done['sources']), ('범위밖', P.OUT_OF_SCOPE, []))

    def test_other_crop_question_is_guided_without_llm(self):
        """REQ-CHT-004: 선택 품목과 다른 품목 질문은 품목 변경 안내 (LLM 없음)"""
        ev = sse(self.ask('배 잎에 붉은 반점이 생겨요', item_id=self.apple.item_id))
        self.agent.assert_not_called()
        self.assertIn('품목을 배', dict(ev)['done']['answer'])

    def test_other_crop_found_by_agent_is_guided_too(self):
        """품종 이름처럼 규칙이 못 잡은 다른 작물은 도구가 잡아 같은 안내를 한다 (신고 → 배)"""
        self.use([search('배 수확 시기', '재배', '배')], '배는 9월에 땁니다.[근거 1]\n')
        done = dict(sse(self.ask('신고는 언제 따요?', item_id=self.apple.item_id)))['done']
        self.search.assert_not_called()
        self.assertEqual(done['answer'], P.OTHER_CROP.format(crop='사과', other='배', other_ro='배로'))
        self.assertEqual(done['sources'], [])

    def test_answer_without_any_tool_is_out_of_scope_notice(self):
        """REQ-CHT-004: 도구를 부르지 않은 답(잡담·범위 밖)은 LLM이 쓴 글 대신 안내 문구로 바꾼다"""
        self.use([], '저녁은 김치찌개가 어떨까요?\n맛있게 드세요.\n')
        ev = sse(self.ask('오늘 점심 뭐 먹지'))
        self.search.assert_not_called()
        done = dict(ev)['done']
        self.assertEqual((done['intent'], done['answer']), ('범위밖', P.OUT_OF_SCOPE))
        self.assertNotIn(P.DISCLAIMER, done['answer'])
        self.assertEqual([d['text'] for e, d in ev if e == 'delta'], [P.OUT_OF_SCOPE])   # LLM 글은 화면에 나가지 않았다

    def test_no_evidence_says_not_found_instead_of_llm_text(self):
        self.use([search()], '아마 탄저병일 겁니다.\n')
        self.search.return_value = []
        ev = sse(self.ask('사과 이상한 증상', item_id=self.apple.item_id))
        done = dict(ev)['done']
        self.assertTrue(done['answer'].startswith(P.NOT_FOUND))
        self.assertNotIn('아마', ''.join(d['text'] for e, d in ev if e == 'delta'))
        self.assertEqual((done['intent'], done['sources']), ('병해충', []))

    def test_preamble_written_with_tool_call_is_dropped(self):
        """도구를 부르는 응답에 섞인 머리말은 답에 넣지 않는다"""
        self.use([search()], ANSWER, pre='자료를 찾아보겠습니다.\n잠시만요.\n')
        ev = sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        self.assertNotIn('찾아보겠습니다', ''.join(d['text'] for e, d in ev if e == 'delta'))
        self.assertNotIn('찾아보겠습니다', dict(ev)['done']['answer'])

    def test_text_streamed_before_another_tool_call_is_reset(self):
        """근거가 생긴 뒤 글을 쓰다가 도구를 또 부르면, 이미 보낸 글을 reset으로 지우게 한다 (화면 글 = 최종 답)"""
        def two_rounds(system, messages, tools, execute, **kw):
            for text, call in (('', search()), ('반점부터 보겠습니다.[근거 1]\n', search('사과 반점'))):
                for ch in _chunks(text):
                    yield 'delta', ch
                yield 'round', result(text), 1
                yield 'tool', *call
                execute(*call)
                yield 'tool_done', *call
            for ch in _chunks(ANSWER):
                yield 'delta', ch
            yield 'round', result(ANSWER), 0
        self.agent.side_effect = two_rounds
        ev = sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        names = [e for e, d in ev]
        last_reset = len(names) - 1 - names[::-1].index('reset')
        self.assertIn('반점부터', ''.join(d['text'] for e, d in ev[:last_reset] if e == 'delta'))
        shown = ''.join(d['text'] for e, d in ev[last_reset:] if e == 'delta')
        self.assertEqual(shown, ANSWER)
        self.assertNotIn('반점부터', dict(ev)['done']['answer'])

    def test_tool_failure_does_not_break_the_answer(self):
        """도구 하나가 예외를 내도 스트림이 끊기지 않는다 (근거가 없으니 '확인되지 않습니다')"""
        self.use([search()], '모르겠습니다.\n')
        self.search.side_effect = RuntimeError('boom')
        done = dict(sse(self.ask('사과 반점', item_id=self.apple.item_id)))['done']
        self.assertTrue(done['answer'].startswith(P.NOT_FOUND))

    def test_llm_failure_sends_error_event(self):
        self.agent.side_effect = LlmError('unavailable', 'x')
        ev = sse(self.ask('사과 반점', item_id=self.apple.item_id))
        self.assertEqual(ev[-1], ('error', {'code': 'UPSTREAM_ERROR',
                                            'message': '답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.'}))

    def test_same_question_is_served_from_cache(self):
        """REQ-NFR-002: 같은 질문 재요청은 캐시로 (LLM 다시 안 부름)"""
        self.use([search()], ANSWER)
        first = dict(sse(self.ask('사과 열매 반점', item_id=self.apple.item_id)))['done']
        second = dict(sse(self.ask('사과 열매 반점', item_id=self.apple.item_id)))['done']
        self.assertEqual(self.agent.call_count, 1)
        self.assertTrue(second['cached'])
        self.assertEqual(second['answer'], first['answer'])

    def test_cache_is_not_shared_when_my_farm_decides_the_crop(self):
        """품목을 고르지 않으면 내 농사가 검색 품목을 정한다 → 사과 농가의 답이 배 농가에게 캐시로 나가면 안 된다"""
        from agent.models import MyFarm
        MyFarm.objects.create(user=self.user, item=self.apple, stage='GROWING')
        MyFarm.objects.create(user=self.other, item=self.pear, stage='GROWING')
        self.use([search('사과 전정', '재배', '사과')], '사과 전정 방법입니다.[근거 1]\n')
        sse(self.ask('전정은 어떻게 하나요?'))
        self.client.force_login(self.other)
        self.use([search('배 전정', '재배', '배')], '배 전정 방법입니다.[근거 1]\n')
        done = dict(sse(self.ask('전정은 어떻게 하나요?')))['done']
        self.assertFalse(done['cached'])
        self.assertIn('배 전정', done['answer'])


class NoItemSelectedTests(ChatBase):
    """채팅 화면은 품목을 보내지 않는다. 에이전트가 질문에서 작물을 알아내 도구에 넣는다"""

    def test_crop_in_question_filters_search(self):
        self.use([search(crop='사과')], ANSWER)
        sse(self.ask('사과 열매에 둥근 반점이 생겨요'))
        self.assertEqual(self.search.call_args.kwargs['crop'], '사과')
        self.assertEqual(self.search.call_args.kwargs['queries'], ['사과 탄저병'])

    def test_no_crop_searches_all_documents(self):
        self.use([search('늦서리 대비', '날씨재해', None)], '서리 대비 방법입니다.[근거 1]\n')
        sse(self.ask('늦서리가 걱정돼요'))
        self.assertIsNone(self.search.call_args.kwargs['crop'])

    def test_crop_not_in_item_table_is_not_used_as_filter(self):
        self.use([search('용과 재배', '재배', '용과')], '재배 방법입니다.[근거 1]\n')
        sse(self.ask('용과는 어떻게 키워요?'))
        self.assertIsNone(self.search.call_args.kwargs['crop'])

    def test_two_crops_search_all_documents(self):
        self.use([search('서리 피해', '날씨재해', '사과')], '둘 다 저온에 약합니다.[근거 1]\n')
        sse(self.ask('사과와 배 중 어느 쪽이 서리에 약해요?'))
        self.assertIsNone(self.search.call_args.kwargs['crop'])

    def test_sale_question_uses_crop_from_question(self):
        self.use([sale(crop='사과')])
        done = dict(sse(self.ask('사과를 언제 팔까?')))['done']
        self.assertEqual(done['answer'], P.ASK_VOLUME.format(crop_eul='사과를'))

    def test_sale_and_price_without_crop_ask_for_crop(self):
        self.use([sale()])
        self.assertEqual(dict(sse(self.ask('어디서 팔까요?')))['done']['answer'], P.ASK_CROP)
        self.use([price()])
        self.assertEqual(dict(sse(self.ask('요즘 왜 이렇게 싸요?')))['done']['answer'], P.ASK_PRICE_CROP)
        self.use([sale(crop='용과', volume_kg=10)])
        self.assertEqual(dict(sse(self.ask('용과 10kg 어디서 팔까요?')))['done']['answer'],
                         P.UNKNOWN_CROP.format(crop_eun='용과는'))


class SalesFlowTests(ChatBase):
    """REQ-CHT-002: "사과 어디서 팔까?" → 물량을 되묻고, 답하면 추천 결과를 설명"""

    def test_asks_volume_then_explains_recommendation(self):
        self.use([sale(crop='사과')], '에이전트가 쓴 글은 쓰지 않는다.\n')
        ev = sse(self.ask('사과 어디서 팔까?', item_id=self.apple.item_id))
        done = dict(ev)['done']
        self.assertEqual((done['intent'], done['answer']), ('판매', P.ASK_VOLUME.format(crop_eul='사과를')))
        self.assertNotIn(P.DISCLAIMER, done['answer'])
        self.assertEqual(done['sources'], [])
        # 되물을 때는 도구를 부른 응답 하나로 끝난다 (답변 LLM을 부르지 않는다)
        self.assertEqual(ChatMessage.objects.get(pk=done['message_id']).input_tokens, 10)

        fake = self.use([sale(crop='사과', volume_kg=500)], '천안 시장이 1,500,000원으로 가장 많이 남습니다.[근거 1]\n')
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec:
            ev = sse(self.ask('500kg', session_id=done['session_id'], item_id=self.apple.item_id))
        rec.assert_called_once()
        self.assertEqual(rec.call_args.args[2], 500)
        done2 = dict(ev)['done']
        self.assertEqual(done2['intent'], '판매')
        self.assertIn('천안', done2['answer'])
        self.assertEqual(done2['sources'][0]['title'], '팜잇 판매 추천 계산')
        self.assertEqual(done2['recommendation']['volume_kg'], 500)
        # 이전 대화가 에이전트에 들어간다
        self.assertIn('사과 어디서 팔까?', fake.content)

    def test_no_forecast_is_explained_without_llm_answer(self):
        self.use([sale(crop='사과', volume_kg=100)], '에이전트가 쓴 글\n')
        with mock.patch('chat.views._recommend', return_value=(503, None, None)):
            ev = sse(self.ask('사과 100kg 어디서 팔까', item_id=self.apple.item_id))
        self.assertEqual(dict(ev)['done']['answer'], P.NO_FORECAST_YET.format(crop='사과'))

    def test_my_farm_volume_is_looked_up_by_server_not_shown_to_agent(self):
        """내 농사의 등록 물량은 서버가 직접 찾아 쓴다 (2026-12-13 정책 변경). 에이전트 입력에는 넣지 않는다"""
        from agent.models import MyFarm
        MyFarm.objects.create(user=self.user, item=self.apple, stage='SELLING', expected_volume_kg=777)
        fake = self.use([sale(crop='사과')], '천안.[근거 1]\n')
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec:
            done = dict(sse(self.ask('사과 어디서 팔까?')))['done']
        self.assertIn('- 사과: 판매 중', fake.content)
        self.assertNotIn('777', fake.content)
        self.assertEqual(rec.call_args.args[2], 777)
        self.assertIn('물량을 다시 묻거나 알려 달라고 하지 않는다', fake.results[0])
        self.assertIn('내 농사에 등록한 물량 777kg 기준', done['answer'])


class AgentTests(ChatBase):
    """REQ-AGT-009: 여러 자료가 필요한 질문에 함께 답하고, 내 농사와 오늘 할 일을 안다"""
    WEATHER = [{'title': '충남 천안시 날씨와 3일 예보', 'source_label': '기상청 초단기실황·단기예보', 'url': '',
                'source_type': 'weather', 'text': '- 내일: 최저 -8도, 최고 1도'}]

    def mixed(self, text):
        self.use([('weather', {}), sale(crop='사과', volume_kg=500), search('사과 한파 대비', '날씨재해')], text)
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND), \
                mock.patch('agent.tools.weather', return_value=self.WEATHER):
            return sse(self.ask('다음 주 한파라는데 사과 지금 팔까? 500kg이야'))

    def test_mixed_question_is_answered_from_both_sources(self):
        ev = self.mixed('한파 전에 파는 것이 좋습니다.[근거 1][근거 2]\n나무 밑동을 싸 주세요.[근거 3]\n')
        done = dict(ev)['done']
        self.assertEqual((done['intent'], done['intent_label']), ('종합', '종합 상담'))
        # 근거 번호는 한 답변 안에서 이어진다: 날씨 1, 판매 추천 2, 자료 검색 3~4
        self.assertEqual([(s['n'], s['source_type']) for s in done['sources']],
                         [(1, 'weather'), (2, 'recommendation'), (3, 'ncpms_pest')])
        self.assertIn('recommendation', done)
        self.assertEqual([d['step'] for e, d in ev if e == 'status'], ['think', 'weather', 'recommend', 'search', 'answer'])
        self.assertEqual(ChatMessage.objects.get(pk=done['message_id']).intent, '종합')
        # 대화 기록에서도 역할 이름이 보인다
        detail = self.client.get(f"/api/chat/sessions/{done['session_id']}").json()['data']
        self.assertEqual(detail['messages'][1]['intent_label'], '종합 상담')

    def test_evidence_numbers_continue_across_tools(self):
        fake = agent([('weather', {}), search()], ANSWER)
        self.agent.side_effect = fake
        with mock.patch('agent.tools.weather', return_value=self.WEATHER):
            sse(self.ask('사과 한파 대비'))
        self.assertTrue(fake.results[0].startswith('[근거 1] 기상청'))
        self.assertTrue(fake.results[1].startswith('[근거 2] NCPMS | 사과 탄저병'))
        self.assertIn('[근거 3] NCPMS | 사과 갈색무늬병', fake.results[1])

    def test_answers_with_personal_data_are_not_cached(self):
        for _ in range(2):
            done = dict(self.mixed('한파 전에 파세요.[근거 2]\n'))['done']
            self.assertFalse(done['cached'])
        self.assertEqual(self.agent.call_count, 2)

    def test_same_document_is_not_listed_twice(self):
        fake = self.use([search('사과 탄저병'), search('사과 반점')], ANSWER)
        done = dict(sse(self.ask('사과 열매 반점')))['done']
        self.assertEqual(fake.results[1], '자료 없음')
        self.assertEqual([s['n'] for s in done['sources']], [1])

    def test_why_today_is_answered_from_todays_todos(self):
        """수용 기준: "왜 오늘 해야 해?"라고 물으면 오늘 할 일의 근거로 답한다"""
        from agent.models import DailyBrief, DailyTodo, MyFarm
        from prices.views import _today_kst
        farm = MyFarm.objects.create(user=self.user, item=self.apple, stage='GROWING')
        MyFarm.objects.create(user=self.user, item=self.pear, stage='PREPARE')   # 오늘 것이 아직 없는 내 농사
        brief = DailyBrief.objects.create(farm=farm, brief_date=_today_kst(), status='OK', summary='한파 대비', trigger='DAILY')
        DailyTodo.objects.create(brief=brief, position=1, title='밑동을 싸 주세요', reason='내일 최저 -8도입니다.',
                                 sources=[{'title': '날씨', 'source_label': '기상청', 'url': '', 'source_type': 'weather'}])
        DailyTodo.objects.create(brief=brief, position=2, title='전정을 시작하세요', reason='전정 시기입니다.', sources=[],
                                 done_at=timezone.now())
        fake = self.use([('my_todos', {'include_done': True})], '내일 최저 -8도라서입니다.[근거 1]\n')
        done = dict(sse(self.ask('밑동 싸는 거 왜 오늘 해야 해?')))['done']
        self.assertEqual((done['intent'], done['intent_label']), ('내농사', '내 농사 상담'))
        self.assertEqual(done['sources'][0]['source_type'], 'daily_brief')
        text = fake.results[0]
        self.assertIn('- 아직 안 함: 밑동을 싸 주세요 / 왜 오늘인지: 내일 최저 -8도입니다. / 나온 자료: 기상청', text)
        self.assertIn('- 끝냄: 전정을 시작하세요', text)
        self.assertIn('배 오늘 할 일', text)
        self.assertIn('아직 만들어지지 않았다', text)
        self.assertIn('- 사과: 재배 중\n- 배: 준비 중', fake.content)

    def test_todos_question_without_farm_guides_to_register(self):
        self.use([('my_todos', {})], '지어낸 할 일\n')
        done = dict(sse(self.ask('오늘 뭐 해야 해?')))['done']
        self.assertEqual((done['intent'], done['answer'], done['sources']), ('내농사', agent_tools.NO_FARM, []))

    def test_other_users_todos_are_not_read(self):
        from agent.models import DailyBrief, DailyTodo, MyFarm
        from prices.views import _today_kst
        farm = MyFarm.objects.create(user=self.other, item=self.apple)
        brief = DailyBrief.objects.create(farm=farm, brief_date=_today_kst(), status='OK', summary='s', trigger='DAILY')
        DailyTodo.objects.create(brief=brief, position=1, title='남의 할 일', reason='r', sources=[])
        self.use([('my_todos', {})], '답\n')
        self.assertEqual(dict(sse(self.ask('오늘 뭐 해야 해?')))['done']['answer'], agent_tools.NO_FARM)

    def test_schedule_and_alerts_use_the_daily_agent_tools(self):
        from farming.models import FarmSchedule
        FarmSchedule.objects.create(item=self.apple, task_name='전정', stage='생육과정(주요농작업)',
                                    start_month=1, start_period='상', end_month=12, end_period='하')
        fake = self.use([('farm_schedule', {'crop': '사과'}), ('alerts', {}), ('farm_schedule', {'crop': '용과'})],
                        '지금은 전정 시기입니다.[근거 1]\n')
        done = dict(sse(self.ask('사과 지금 뭐 해야 해요?')))['done']
        self.assertEqual((done['intent'], done['sources'][0]['source_type']), ('재배', 'farm_schedule'))
        self.assertIn('전정', fake.results[0])
        self.assertEqual(fake.results[1:], ['자료 없음', '자료 없음'])   # 받은 알림 없음, 품목표에 없는 작물

    def test_agent_prompt_is_fixed_and_question_goes_in_user_message(self):
        """시스템 프롬프트에는 바뀌는 값을 넣지 않는다 (프롬프트 캐시). 도구 정의도 매번 같다"""
        fake = self.use([], '')
        sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        args, kwargs = self.agent.call_args
        self.assertIs(args[0], P.AGENT_SYSTEM)
        self.assertEqual([t['name'] for t in args[2]], list(agent_tools.TOOLS))
        self.assertEqual(kwargs['max_rounds'], service.MAX_TOOL_ROUNDS)
        self.assertIn('[선택 품목]\n사과', fake.content)
        self.assertIn('[내 농사]\n(없음)', fake.content)
        self.assertIn('[질문]\n사과 열매 반점', fake.content)


class LimitAndAuthTests(ChatBase):
    def test_21st_question_is_limited(self):
        """REQ-NFR-008: 21번째 질문에 한도 안내 (429 CHAT_DAILY_LIMIT)"""
        s = ChatSession.objects.create(user=self.user, title='t')
        ChatMessage.objects.bulk_create([ChatMessage(session=s, role='user', content='q') for _ in range(20)])
        res = self.ask('사과 반점')
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.json()['error']['code'], 'CHAT_DAILY_LIMIT')
        self.assertIn('Retry-After', res)
        self.agent.assert_not_called()

    def test_staff_has_no_daily_limit(self):
        """관리자(is_staff)는 20번을 넘겨도 묻을 수 있고, 남은 횟수는 null"""
        self.user.is_staff = True
        self.user.save()
        s = ChatSession.objects.create(user=self.user, title='t')
        ChatMessage.objects.bulk_create([ChatMessage(session=s, role='user', content='q') for _ in range(20)])
        self.use([search()], ANSWER)
        ev = sse(self.ask('사과 반점'))
        self.assertIsNone(dict(ev)['session']['remaining_today'])
        self.assertIsNone(dict(ev)['done']['remaining_today'])
        self.assertIsNone(self.client.get('/api/users/me').json()['data']['chat_remaining_today'])

    def test_yesterday_questions_do_not_count(self):
        s = ChatSession.objects.create(user=self.user, title='t')
        ChatMessage.objects.bulk_create([ChatMessage(session=s, role='user', content='q') for _ in range(20)])
        ChatMessage.objects.filter(session=s).update(created_at=timezone.now() - timedelta(days=1))
        res = self.ask('사과 반점')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(dict(sse(res))['session']['remaining_today'], 19)

    @override_settings(LLM_DAILY_LIMIT=1)
    def test_me_shows_remaining_today(self):
        sse(self.ask('질문'))
        self.assertEqual(self.client.get('/api/users/me').json()['data']['chat_remaining_today'], 0)

    def test_requires_login(self):
        self.assertEqual(APIClient().post(URL, {'message': 'x'}, format='json').status_code, 401)

    def test_requires_csrf(self):
        c = APIClient(enforce_csrf_checks=True)
        c.force_login(self.user)
        res = c.post(URL, {'message': 'x'}, format='json')
        self.assertEqual((res.status_code, res.json()['error']['code']), (403, 'CSRF_FAILED'))

    def test_validation(self):
        self.assertEqual(self.ask('').status_code, 400)
        self.assertEqual(self.ask('x' * 1001).status_code, 400)
        self.assertEqual(self.ask('x', item_id=999999).status_code, 404)

    def test_other_users_session_is_404(self):
        s = ChatSession.objects.create(user=self.other, title='남의 대화')
        self.assertEqual(self.ask('x', session_id=s.id).status_code, 404)
        self.assertEqual(self.client.get(f'/api/chat/sessions/{s.id}').status_code, 404)


class HistoryTests(ChatBase):
    """REQ-CHT-008: 로그인한 회원은 이전 대화 목록을 볼 수 있다"""

    def test_sessions_list_and_detail(self):
        self.use([search()], ANSWER)
        done = dict(sse(self.ask('사과 열매 반점이 생겼어요', item_id=self.apple.item_id)))['done']
        ChatSession.objects.create(user=self.other, title='남의 대화')
        res = self.client.get('/api/chat/sessions').json()
        self.assertEqual(res['meta'], {'page': 1, 'size': 20, 'total': 1})
        self.assertEqual(res['data'][0]['title'], '사과 열매 반점이 생겼어요')
        detail = self.client.get(f"/api/chat/sessions/{done['session_id']}").json()['data']
        self.assertEqual([m['role'] for m in detail['messages']], ['user', 'assistant'])
        self.assertEqual(detail['messages'][1]['intent_label'], '병해충 상담')
        self.assertEqual(detail['messages'][1]['sources'][0]['n'], 1)
        self.assertTrue(detail['created_at'].endswith('+09:00'))

    def test_bad_page_params(self):
        self.assertEqual(self.client.get('/api/chat/sessions?size=500').status_code, 400)

    def test_delete_session_erases_text_but_keeps_quota_and_tokens(self):
        """지운 대화는 안 보이고 글도 남지 않지만, 오늘 질문 수와 토큰 기록은 그대로다 (REQ-NFR-008)"""
        self.use([search()], ANSWER)
        sid = dict(sse(self.ask('사과 열매 반점이 생겼어요')))['done']['session_id']
        before = self.client.get('/api/users/me').json()['data']['chat_remaining_today']
        tokens = ChatMessage.objects.get(session=sid, role='assistant').input_tokens
        url = f'/api/chat/sessions/{sid}'
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get('/api/chat/sessions').json()['meta']['total'], 0)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertEqual(self.ask('이어서', session_id=sid).status_code, 404)
        self.assertEqual(self.client.get('/api/users/me').json()['data']['chat_remaining_today'], before)
        self.assertEqual(ChatSession.objects.get(pk=sid).title, '')
        self.assertEqual([(m.content, m.sources) for m in ChatMessage.objects.filter(session=sid)], [('', []), ('', [])])
        self.assertEqual(ChatMessage.objects.get(session=sid, role='assistant').input_tokens, tokens)

    def test_answer_finished_after_delete_is_not_stored(self):
        s = ChatSession.objects.create(user=self.user, title='t')
        ChatSession.objects.get(pk=s.pk).erase()   # 다른 탭에서 지움
        m = s.add_answer(content='답', sources=[{'n': 1}], input_tokens=7)
        m.refresh_from_db()
        self.assertEqual((m.content, m.sources, m.input_tokens), ('', [], 7))

    def test_cannot_delete_others_session(self):
        s = ChatSession.objects.create(user=self.other, title='남의 대화')
        self.assertEqual(self.client.delete(f'/api/chat/sessions/{s.id}').status_code, 404)
        s.refresh_from_db()
        self.assertEqual((s.title, s.deleted_at), ('남의 대화', None))

    def test_delete_requires_login_and_csrf(self):
        s = ChatSession.objects.create(user=self.user, title='t')
        url = f'/api/chat/sessions/{s.id}'
        self.assertEqual(APIClient().delete(url).status_code, 401)
        c = APIClient(enforce_csrf_checks=True)
        c.force_login(self.user)
        self.assertEqual(c.delete(url).status_code, 403)

    def test_user_delete_cascades_chat(self):
        ChatSession.objects.create(user=self.user, title='t')
        self.user.delete()
        self.assertEqual(ChatSession.objects.count(), 0)


class JosaTests(TestCase):
    def test_josa(self):
        self.assertEqual(P.josa('사과', '을', '를'), '사과를')
        self.assertEqual(P.josa('수박', '을', '를'), '수박을')
        self.assertEqual(P.josa('배', '으로', '로'), '배로')
        self.assertEqual(P.josa('귤', '으로', '로'), '귤로')
        self.assertEqual(P.josa('감귤', '은', '는'), '감귤은')


class LineFilterTests(TestCase):
    def test_cites_and_dose_per_line(self):
        f = service.LineFilter([1, 2])
        out = f.feed('가 [근거 1, 3]\n나 유제 1,000배액 살포') + f.flush()
        self.assertIn('[근거 1]', out)
        self.assertNotIn('3]', out)
        self.assertIn(DOSE_TOKEN, out)


    def test_english_thinking_lines_are_dropped(self):
        """모델이 영어로 흘린 생각 과정은 내보내지 않는다. 영문 약어가 섞인 한국어 줄과 짧은 영문 줄은 둔다"""
        f = service.LineFilter([1])
        out = f.feed('The weather tool returned no data, so I cannot confirm it.\n\n정읍이 좋습니다.[근거 1]\n'
                     '- NPK 비료를 줍니다.\nN-P-K 20-20-20\nI will now write the answer in Korean.') + f.flush()
        self.assertEqual(out, '정읍이 좋습니다.[근거 1]\n- NPK 비료를 줍니다.\nN-P-K 20-20-20\n')
        self.assertEqual(f.text(), '정읍이 좋습니다.[근거 1]\n- NPK 비료를 줍니다.\nN-P-K 20-20-20')


class TesterFollowupTests(ChatBase):
    """tester 지적 보강: 오류 코드, 빈 목록, 정렬·페이지, 스트림 오류, 실제 추천 계산 경로"""

    def code(self, res):
        return res.status_code, res.json()['error']['code']

    def test_error_codes(self):
        anon = APIClient()
        self.assertEqual(self.code(anon.post(URL, {'message': 'x'}, format='json')), (401, 'NOT_AUTHENTICATED'))
        self.assertEqual(self.code(anon.get('/api/chat/sessions')), (401, 'NOT_AUTHENTICATED'))
        self.assertEqual(self.code(anon.get('/api/chat/sessions/1')), (401, 'NOT_AUTHENTICATED'))
        self.assertEqual(self.code(self.ask('')), (400, 'VALIDATION_ERROR'))
        self.assertEqual(self.code(self.ask('x', item_id=999999)), (404, 'NOT_FOUND'))
        self.assertEqual(self.code(self.ask('x', session_id=999999)), (404, 'NOT_FOUND'))
        self.assertEqual(self.code(self.client.get('/api/chat/sessions/999999')), (404, 'NOT_FOUND'))
        for q in ('size=500', 'size=0', 'page=0', 'page=abc'):
            self.assertEqual(self.code(self.client.get(f'/api/chat/sessions?{q}')), (400, 'INVALID_PARAMETER'), q)

    def test_limit_details_retry_after(self):
        s = ChatSession.objects.create(user=self.user, title='t')
        ChatMessage.objects.bulk_create([ChatMessage(session=s, role='user', content='q') for _ in range(20)])
        res = self.ask('질문')
        wait = res.json()['error']['details']['retry_after_seconds']
        self.assertTrue(0 < wait <= 86401)
        self.assertEqual(res['Retry-After'], str(wait))

    def test_empty_list(self):
        res = self.client.get('/api/chat/sessions').json()
        self.assertEqual((res['data'], res['meta']['total']), ([], 0))

    def test_list_is_latest_first_and_paged(self):
        for i in range(3):
            ChatSession.objects.create(user=self.user, title=f'대화{i}')
        res = self.client.get('/api/chat/sessions?size=2&page=2').json()
        self.assertEqual(res['meta'], {'page': 2, 'size': 2, 'total': 3})
        self.assertEqual([s['title'] for s in res['data']], ['대화0'])
        first = self.client.get('/api/chat/sessions?size=2').json()['data']
        self.assertEqual([s['title'] for s in first], ['대화2', '대화1'])

    def test_timeout_and_store_errors_keep_question_counted(self):
        from rag.store import StoreUnavailable
        self.agent.side_effect = LlmError('timeout', 'x')
        ev = sse(self.ask('사과 반점', item_id=self.apple.item_id))
        self.assertEqual(ev[-1][1]['code'], 'UPSTREAM_TIMEOUT')
        # 검색 저장소 장애는 "도구 실패"로 넘기지 않고 오류 이벤트로 알린다
        self.use([search()], '지어낸 답\n')
        self.search.side_effect = StoreUnavailable('ConnectionError')
        ev = sse(self.ask('사과 반점 2', item_id=self.apple.item_id))
        self.assertEqual(ev[-1][1]['code'], 'SERVICE_UNAVAILABLE')
        self.assertEqual(ChatMessage.objects.filter(session__user=self.user, role='user').count(), 2)
        self.assertEqual(ChatMessage.objects.filter(session__user=self.user, role='assistant').count(), 0)
        self.assertEqual(self.client.get('/api/users/me').json()['data']['chat_remaining_today'], 18)

    def test_disclaimer_only_on_answers_not_notices(self):
        ev = sse(self.ask('귀농 보조금 알려줘'))
        self.assertNotIn(P.DISCLAIMER, dict(ev)['done']['answer'])

    def test_sales_uses_real_recommendation_calculation(self):
        """판매 상담이 실제 compute_recommendation(Y08)을 거쳐 1순위 시장을 설명한다"""
        from codes.models import Market
        from prices.models import Forecast
        from prices.views import _today_kst
        m = Market.objects.create(market_id='340101', name='천안', sido='충남', lat=0, lng=0, is_collect=True)
        today = _today_kst()  # 컨테이너 시계(UTC)가 아니라 한국 날짜 기준 (월요일 0~9시 경계)
        week = today - timedelta(days=today.weekday())
        Forecast.objects.create(item=self.apple, market=m, base_week=week, horizon=1, target_week=week,
                                pred_price=3000, lower80=2800, upper80=3200, model_version='t',
                                created_at=timezone.now())
        fake = self.use([sale(crop='사과', volume_kg=100)], '천안이 좋습니다.[근거 1]\n')
        ev = sse(self.ask('사과 100kg 어디서 팔까', item_id=self.apple.item_id))
        done = dict(ev)['done']
        self.assertEqual(done['recommendation']['top'][0]['market_name'], '천안')
        self.assertEqual(done['recommendation']['top'][0]['net_won'], 300000)
        self.assertIn('1순위: 천안', fake.results[0])
        self.assertIn('300,000원', fake.results[0])


class SaleDaysTests(ChatBase):
    """REQ-CHT-002: 질문한 시장 결과만, 추천 주 안의 날짜는 그 시장의 최근 요일별 가격으로"""

    def setUp(self):
        super().setUp()
        from codes.models import Market, MarketClosure
        from prices.models import Forecast, SettlePrice
        from prices.views import _today_kst
        self.today = _today_kst()
        this_week = self.today - timedelta(days=self.today.weekday())
        self.week = this_week + timedelta(weeks=1)
        self.jeongeup = Market.objects.create(market_id='350402', name='정읍', sido='전북', lat=0, lng=0)
        cheonan = Market.objects.create(market_id='340101', name='천안', sido='충남', lat=0, lng=0)
        for m, price_ in ((self.jeongeup, 3000), (cheonan, 5000)):  # 천안이 전체 1순위
            Forecast.objects.create(item=self.apple, market=m, base_week=this_week, horizon=1, target_week=self.week,
                                    pred_price=price_, lower80=price_ - 200, upper80=price_ + 200, model_version='t',
                                    created_at=timezone.now())
        # 정읍 최근 8주: 화요일 +10%, 목요일 +5%, 나머지(월·수·금·토) 기준가. 일요일은 거래 없음
        for w in range(1, 9):
            mon = this_week - timedelta(weeks=w)
            for wd, p in ((0, 1000), (1, 1100), (2, 1000), (3, 1050), (4, 1000), (5, 1000)):
                SettlePrice.objects.create(trade_date=mon + timedelta(days=wd), market=self.jeongeup, item=self.apple,
                                           grade='ALL', avg_price=p, min_price=p, max_price=p, volume_kg=100)
        # 다음 주 목요일은 휴장
        MarketClosure.objects.create(market=self.jeongeup, closure_date=self.week + timedelta(days=3))

    def test_market_in_question_keeps_only_that_market_and_picks_days(self):
        fake = self.use([sale(crop='사과', volume_kg=100)], '정읍에서 파세요.[근거 1]\n')
        ev = sse(self.ask('정읍 시장에서만 팔 건데 며칠에 파는 게 좋을지 날짜 3개 알려줘 100kg',
                          item_id=self.apple.item_id))
        done = dict(ev)['done']
        self.assertEqual([r['market_name'] for r in done['recommendation']['top']], ['정읍'])
        prompt = fake.results[0]
        self.assertIn('정읍 시장 결과만', prompt)
        self.assertIn('농가가 날짜를 물었음: 예', prompt)
        self.assertNotIn('천안', prompt)
        tue, mon = self.week + timedelta(days=1), self.week
        self.assertIn(f'- 1. {tue.isoformat()}(화)', prompt)  # 화요일이 가장 높다
        self.assertNotIn(f'{(self.week + timedelta(days=3)).isoformat()}(목)', prompt)  # 휴장일 제외
        self.assertIn(f'{mon.isoformat()}(월)', prompt)  # 남은 날 중 가장 이른 날
        self.assertNotIn('(일)', prompt)  # 거래 없는 요일 제외

    def test_market_and_date_ask_from_earlier_question_are_used(self):
        """"정읍에서만, 며칠에 팔까?" 다음 "100kg"만 답해도 정읍으로 거르고 날짜를 물은 것으로 본다"""
        self.use([sale(crop='사과')])
        first = dict(sse(self.ask('사과 정읍에서만 팔 건데 며칠에 팔까', item_id=self.apple.item_id)))['done']
        fake = self.use([sale(crop='사과', volume_kg=100)], '정읍.[근거 1]\n')
        done = dict(sse(self.ask('100kg', session_id=first['session_id'], item_id=self.apple.item_id)))['done']
        self.assertEqual([r['market_name'] for r in done['recommendation']['top']], ['정읍'])
        self.assertIn('농가가 날짜를 물었음: 예', fake.results[0])

    def test_without_market_uses_top_market_and_says_when_no_history(self):
        fake = self.use([sale(crop='사과', volume_kg=100)], '천안.[근거 1]\n')
        sse(self.ask('사과 100kg 어디서 팔까', item_id=self.apple.item_id))
        prompt = fake.results[0]
        self.assertIn('1순위: 천안', prompt)
        self.assertIn('[추천 날짜] 천안 시장. 농가가 날짜를 물었음: 아니오', prompt)
        self.assertIn('날짜를 고르지 못했습니다', prompt)  # 천안 정산 기록 없음


class ReviewerFollowupTests(ChatBase):
    """reviewer 지적 보강"""

    def test_weather_forecast_words_go_to_agent(self):
        self.use([search('사과 서리 피해', '날씨재해')], '방상팬을 켭니다.[근거 1]\n')
        ev = sse(self.ask('날씨 예보에 서리 온다는데 사과 어떻게 대비해요?', item_id=self.apple.item_id))
        self.agent.assert_called()
        self.assertEqual(dict(ev)['done']['intent'], '날씨재해')

    def test_tax_question_goes_to_agent(self):
        self.use([sale(crop='사과')])
        ev = sse(self.ask('세금 떼면 얼마 남아요?', item_id=self.apple.item_id))
        self.agent.assert_called()
        self.assertEqual(dict(ev)['done']['intent'], '판매')

    def test_nan_or_huge_volume_asks_again(self):
        for bad in ('NaN', 'Infinity', float('nan'), 1e12, -5, 0, '많이', None, [500]):
            self.use([sale(crop='사과', volume_kg=bad)])
            with mock.patch('chat.views._recommend') as rec:
                ev = sse(self.ask(f'사과 {bad} 팔래요', item_id=self.apple.item_id))
            rec.assert_not_called()
            self.assertIn('물량', dict(ev)['done']['answer'], bad)

    def test_bad_desired_date_is_ignored(self):
        self.use([sale(crop='사과', volume_kg=100, desired_date='다음 주')], '천안.[근거 1]\n')
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec:
            sse(self.ask('사과 100kg 다음 주에 팔래요', item_id=self.apple.item_id))
        self.assertIsNone(rec.call_args.args[3])

    def test_unexpected_error_sends_internal_error_event(self):
        self.agent.side_effect = RuntimeError('boom')
        with self.assertLogs('chat.views', level='ERROR'):
            ev = sse(self.ask('사과 반점', item_id=self.apple.item_id))
        self.assertEqual(ev[-1][1]['code'], 'INTERNAL_ERROR')

    def test_dose_in_next_sentence_is_masked(self):
        f = service.LineFilter([1])
        out = f.feed('만코제브 수화제를 쓰세요. 500배로 타서 뿌립니다.\n물 20L당 20g씩 뿌리세요.\n')
        self.assertNotIn('500배', out)
        self.assertNotIn('20g', out)

    def test_desired_week_row_is_included(self):
        rows = [{'rank': i, 'market_name': f'시장{i}', 'target_week': '2026-11-16', 'pred_price': 1.0, 'lower80': 1.0,
                 'upper80': 1.0, 'net_won': 100 - i, 'net_low_won': 0, 'net_high_won': 0, 'transport_won': 0,
                 'storage_won': 0, 'is_closed': False, 'closed_dates': [], 'holiday_notice': None,
                 'is_desired': i == 7} for i in range(1, 9)]
        text = service._sales_result_text({'forecast_available': True, 'results': rows},
                                          {'volume_kg': 1, 'base_week': 'x', 'costs': {'transport_applied': True}})
        self.assertIn('7순위: 시장7', text)
        self.assertIn('농가가 원한 판매 주', text)
        self.assertNotIn('8순위', text)


class GuideLinkFlowTests(ChatBase):
    """Y11 REQ-CHT-007: 재배·재해 답변 아래 원문 링크(최대 2개), 같은 질문 캐시에도 포함"""
    LINKS = [{'book': '농업기술길잡이5_사과재배', 'title': '제7장 병해충 방제', 'page': 210, 'url': 'http://x/7',
              'license': '농촌진흥청 농업기술길잡이, 공공누리 제4유형'}]

    def test_rag_answer_done_event_has_guide_links_and_cache_keeps_them(self):
        self.use([search()], ANSWER)
        with mock.patch('chat.service.guide.links_for', return_value=self.LINKS) as links:
            done = dict(sse(self.ask('사과 열매에 둥근 반점이 생겨요', item_id=self.apple.item_id)))['done']
            self.assertEqual(done['guide_links'], self.LINKS)
            self.assertEqual(links.call_args.args[:3], ('사과', '병해충', '사과 열매에 둥근 반점이 생겨요'))
            self.assertEqual(links.call_args.args[3], ['사과 탄저병'])  # 에이전트가 만든 검색어도 쓴다
            cached = dict(sse(self.ask('사과 열매에 둥근 반점이 생겨요', item_id=self.apple.item_id)))['done']
        self.assertTrue(cached['cached'])
        self.assertEqual(cached['guide_links'], self.LINKS)

    def test_notices_and_sales_have_no_guide_links(self):
        done = dict(sse(self.ask('오늘 점심 뭐 먹지', item_id=self.apple.item_id)))['done']
        self.assertNotIn('guide_links', done)
        self.use([sale(crop='사과')])
        done = dict(sse(self.ask('사과 팔까요', item_id=self.apple.item_id)))['done']
        self.assertNotIn('guide_links', done)
        self.use([sale(crop='사과', volume_kg=100)], '천안.[근거 1]\n')
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND):
            done = dict(sse(self.ask('사과 100kg 팔까요', item_id=self.apple.item_id)))['done']
        self.assertNotIn('guide_links', done)

    def test_broken_guide_file_does_not_lose_the_answer(self):
        self.use([search()], ANSWER)
        with mock.patch('chat.service.guide.links_for', side_effect=ValueError('깨진 파일')):
            done = dict(sse(self.ask('사과 열매에 둥근 반점이 생겨요', item_id=self.apple.item_id)))['done']
        self.assertIn('탄저병', done['answer'])
        self.assertEqual(done['guide_links'], [])

    def test_crop_without_guide_gets_empty_list(self):
        self.use([search()], ANSWER)
        with mock.patch('rag.guide_links.guides', return_value={}):
            done = dict(sse(self.ask('사과 열매에 둥근 반점이 생겨요', item_id=self.apple.item_id)))['done']
        self.assertEqual(done['guide_links'], [])

    def test_real_matching_returns_at_most_two_links_for_chosen_crop(self):
        self.use([search('사과 늦서리', '날씨재해')], '서리 대비가 필요합니다.[근거 1]\n')
        doc = {'title': '농업기술길잡이5_사과재배', 'rows': [
            {'indexName': '제8장 기상재해', 'indexLevel': '1', 'indexPage': '312', 'ebookUrl': 'http://www.nongsaro.go.kr/u9', 'chapter': '제8장 기상재해'},
            {'indexName': '늦서리', 'indexLevel': '2', 'indexPage': '318', 'ebookUrl': 'http://www.nongsaro.go.kr/u10', 'chapter': '제8장 기상재해'}]}
        with mock.patch('rag.guide_links.guides', return_value={'사과': doc}):
            done = dict(sse(self.ask('사과 늦서리가 걱정돼요', item_id=self.apple.item_id)))['done']
        self.assertEqual([l['title'] for l in done['guide_links']], ['늦서리'])
        self.assertLessEqual(len(done['guide_links']), 2)


class PriceFlowTests(ChatBase):
    """REQ-CHT-009: "9월 14일 주에 왜 가격이 높았어?" → 그 무렵 가격·물량·명절·사건을 근거로 설명"""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from datetime import date
        from decimal import Decimal

        from alerts.models import PastCase
        from codes.models import Holiday, Market
        from prices.models import SettlePrice
        cls.m1 = Market.objects.create(market_id='250001', name='대전오정', sido='대전', lat=36, lng=127, is_collect=True)
        cls.m2 = Market.objects.create(market_id='350201', name='정읍', sido='전북', lat=35, lng=126)
        # 8/17 주 ~ 9/28 주 월요일 거래. 9/14 주가 가격·물량 최고
        weeks = {'2026-08-17': (4200, 5000), '2026-08-24': (4100, 6000), '2026-08-31': (4250, 7000),
                 '2026-09-07': (4300, 9000), '2026-09-14': (4600, 12000), '2026-09-21': (3800, 3000),
                 '2025-09-15': (4000, 10000)}
        for d, (p, v) in weeks.items():
            for m in (cls.m1, cls.m2):
                SettlePrice.objects.create(trade_date=date.fromisoformat(d), market=m, item=cls.apple, grade='ALL',
                                           avg_price=Decimal(p), min_price=Decimal(p), max_price=Decimal(p),
                                           volume_kg=Decimal(v))
        for d in ('2026-09-24', '2026-09-25', '2026-09-26'):
            Holiday.objects.create(holiday_date=date.fromisoformat(d), name='추석')
        for m in (cls.m1, cls.m2):  # 같은 사건이 시장마다 들어 있다 → 근거에는 한 번만
            PastCase.objects.create(item=cls.apple, market=m, event_type='HEAT_WAVE', sido='경상북도',
                                    event_start=date(2026, 8, 22), event_end=date(2026, 8, 27),
                                    base_week=date(2026, 8, 17), base_price=Decimal(4200),
                                    detail={'share': 38.3, 'places': ['경상북도 안동시']}, computed_at=timezone.now())

    def test_build_collects_prices_holiday_and_events(self):
        from datetime import date

        from chat import price_context
        ev = price_context.build(self.apple, date(2026, 9, 16), '9월 14일 주에 왜 비쌌어?', date(2026, 11, 18))
        titles = [e['title'] for e in ev]
        self.assertIn('전국 공영도매시장 합계', titles[0])
        text = ev[0]['text']
        self.assertIn('2026-09-14 주: 4,600원/kg, 거래 물량 24.0톤 ← 물은 주', text)
        self.assertIn('가장 높았습니다', text)
        self.assertIn('거래 물량도 앞뒤', text)
        self.assertTrue(any('1년 전' in t for t in titles))
        hol = next(e for e in ev if e['title'] == '가까운 명절')
        self.assertIn('추석 연휴: 2026-09-24 ~ 2026-09-26 (물은 주 월요일로부터 10일 뒤)', hol['text'])
        events = next(e for e in ev if '사건' in e['title'])
        self.assertEqual(events['text'].count('폭염'), 1)
        self.assertEqual([e['n'] for e in ev], list(range(1, len(ev) + 1)))

    def test_market_name_in_question_uses_that_market(self):
        from datetime import date

        from chat import price_context
        ev = price_context.build(self.apple, date(2026, 9, 14), '정읍 9월 14일 주 가격', date(2026, 11, 18))
        self.assertIn('정읍 시장', ev[0]['title'])
        self.assertIn('4,600원/kg, 거래 물량 12.0톤', ev[0]['text'])

    def test_screen_market_is_used_when_question_has_no_market(self):
        fake = self.use([price(crop='사과', date='2026-09-14')], '정읍 시장 기준입니다.[근거 1]\n')
        sse(self.ask('9월 14일 주에 왜 비쌌어?', item_id=self.apple.item_id, market_id='350201'))
        self.assertIn('정읍 시장', fake.results[0])
        res = self.ask('9월 14일 주에 왜 비쌌어?', item_id=self.apple.item_id, market_id='999999')
        self.assertEqual(res.status_code, 404)

    def test_no_trade_gives_notice_instead_of_llm_text(self):
        self.use([price(crop='사과', date='2024-01-08')], '지어낸 설명\n')
        ev = sse(self.ask('2024년 1월 8일 주에 왜 쌌어?', item_id=self.apple.item_id))
        done = dict(ev)['done']
        self.assertEqual(done['intent'], '시세')
        self.assertEqual(done['answer'], P.NO_PRICE_DATA.format(crop='사과', week='2024-01-08'))

    def test_price_question_is_explained_with_price_sources(self):
        fake = self.use([price(crop='사과', date='2026-09-14')],
                        '추석 전 주라 가격과 물량이 모두 가장 높았습니다.[근거 1][근거 3]\n')
        ev = sse(self.ask('9월 14일 주에는 왜 이렇게 높은 가격이 형성되었어?', item_id=self.apple.item_id))
        done = dict(ev)['done']
        self.assertEqual(done['intent'], '시세')
        self.assertEqual(done['intent_label'], '시세 상담')
        self.assertEqual([s['n'] for s in done['sources']], [1, 3])
        self.assertEqual(done['sources'][0]['source_type'], 'price_fact')
        self.assertIn('2026-09-14 주', fake.results[0])
        self.assertIn('추석', fake.results[0])
        self.search.assert_not_called()  # RAG 문서 검색은 하지 않는다
        self.assertEqual(ChatMessage.objects.filter(intent='시세').count(), 1)
        self.assertFalse(dict(sse(self.ask('9월 14일 주에는 왜 이렇게 높은 가격이 형성되었어?', item_id=self.apple.item_id)))
                         ['done']['cached'])   # 시세 답은 캐시하지 않는다 (데이터가 매일 바뀐다)

    def test_price_numbers_continue_after_other_tool(self):
        """가격 근거는 자체 번호(1부터)를 갖고 오지만, 앞 도구 뒤에 이어 다시 매긴다"""
        fake = self.use([search(), price(crop='사과', date='2026-09-14')], '답.[근거 3]\n')
        done = dict(sse(self.ask('9월 14일 주에 왜 비쌌고 병은 왜 생겼어?', item_id=self.apple.item_id)))['done']
        self.assertTrue(fake.results[1].startswith('[근거 3] 팜잇 (aT 정산가격)'))
        self.assertEqual((done['intent'], done['sources'][0]['source_type']), ('종합', 'price_fact'))

    def test_parse_target_moves_future_date_back_a_year(self):
        from datetime import date

        from chat import price_context
        today = date(2026, 3, 2)
        self.assertEqual(price_context.parse_target('2026-09-14', today), date(2025, 9, 14))
        self.assertEqual(price_context.parse_target('2026-02-02', today), date(2026, 2, 2))
        self.assertIsNone(price_context.parse_target('9월', today))
        # 질문에 연도가 없으면 분류기가 준 연도 대신 올해(오늘 이전) 날짜로
        nov = date(2026, 11, 18)
        self.assertEqual(price_context.parse_target('2025-09-14', nov, '9월 14일 주에 왜 비쌌어?'), date(2026, 9, 14))
        self.assertEqual(price_context.parse_target('2025-09-14', nov, '작년 9월 14일 주'), date(2025, 9, 14))
        self.assertEqual(price_context.default_target(date(2026, 11, 18)), date(2026, 11, 9))


class SellVerbIsNotCropTests(TestCase):
    """'팔다'의 활용(파는 게·파면)을 작물 '파'로 잡지 않는다 (2026-11-18 "어디서 파는게 좋을까?" → 다른 품목 안내 버그)"""

    def test_sell_verb(self):
        from rag import crops
        known = ['사과', '파', '배']
        self.assertEqual(crops.find_crops('2주 후에 어디서 파는게 좋을까?', known), [])
        self.assertEqual(crops.find_crops('언제 파면 좋아?', known), [])
        self.assertEqual(crops.find_crops('파는 언제 심어?', known), ['파'])
        self.assertEqual(crops.find_crops('사과 파는 곳', known), ['사과'])


class LlmCompareSummaryTests(TestCase):
    """llm_compare 요약: 역할 정확도·평균 시간·토큰·근거 인용(LLM이 답을 쓴 질문만)·오류"""

    def test_summarize(self):
        from chat.management.commands.llm_compare import summarize
        rows = [
            {'intent': '판매', 'ms': 1000, 'in': 10, 'out': 5, 'sources': 1, 'error': ''},
            {'intent': '재배', 'ms': 3000, 'in': 20, 'out': 0, 'sources': 0, 'error': ''},   # 되묻기: LLM 답변 없음
            {'intent': None, 'ms': 2000, 'in': 0, 'out': 0, 'sources': 0, 'error': 'timeout'},
        ]
        s = summarize(rows, ['판매', '병해충', '시세'])
        self.assertEqual(s, {'intent_ok': 1, 'n': 3, 'errors': 1, 'avg_ms': 2000, 'in': 30, 'out': 5,
                             'cited': 1, 'answered': 1})


PHOTO = 'data:image/jpeg;base64,/9j/4AAQSkZJRg=='


def photo_json(**kw):
    data = {'is_crop': True, 'crop': '사과', 'symptoms': '열매에 둥근 갈색 반점이 여러 개 있음', 'queries': ['사과 탄저병']}
    data.update(kw)
    return result(json.dumps(data, ensure_ascii=False))


def has_image(content):
    return isinstance(content, list) and any(b.get('type') == 'image' for b in content)


class PhotoTests(ChatBase):
    """REQ-CHT-010: 사진을 올리면 증상을 읽어 병해충 상담으로 답한다."""

    def test_known_crop_photo_is_answered_from_documents(self):
        self.complete.return_value = photo_json()
        self.stream.side_effect = stream_of('탄저병일 수 있습니다.[근거 1]\n')
        ev = sse(self.client.post(URL, {'image': PHOTO}, format='json'))  # 질문 없이 사진만
        # 사진은 판독 호출에만 들어간다. 답변은 판독한 증상 글과 근거로 쓴다
        self.assertTrue(has_image(self.complete.call_args.args[1][0]['content']))
        self.assertEqual(self.search.call_args.kwargs['crop'], '사과')
        self.assertIn('둥근 갈색 반점', self.search.call_args.args[0])
        answer_content = self.stream.call_args.args[1][0]['content']
        self.assertIsInstance(answer_content, str)
        self.assertIn('사진에서 본 증상', answer_content)
        done = dict(ev)['done']
        self.assertEqual((done['intent'], [s['n'] for s in done['sources']]), ('병해충', [1]))
        self.assertNotIn(P.PHOTO_ONLY_NOTICE, done['answer'])
        self.assertTrue(done['answer'].endswith(P.DISCLAIMER))
        self.assertIn({'step': 'photo', 'message': '사진을 살펴보는 중'}, [d for e, d in ev if e == 'status'])

    def test_photo_itself_is_not_saved(self):
        self.complete.return_value = photo_json()
        self.stream.side_effect = stream_of('탄저병일 수 있습니다.[근거 1]\n')
        sse(self.ask('이거 무슨 병이에요?', image=PHOTO))
        session = ChatSession.objects.get(user=self.user)
        self.assertEqual(session.title, '[사진] 이거 무슨 병이에요?')
        contents = list(session.messages.values_list('content', flat=True))
        self.assertEqual(contents[0], '[사진] 이거 무슨 병이에요?')
        self.assertFalse(any('base64' in c or '/9j/' in c for c in contents))

    def test_crop_not_in_item_table_is_answered_from_photo_only(self):
        """품목표에 없는 작물: 자료를 찾지 않고 사진만 보고 답하며, 추정이라는 안내를 붙인다"""
        self.complete.return_value = photo_json(crop='용과', queries=[])
        self.stream.side_effect = stream_of('줄기에 갈색 반점이 보입니다.[근거 1]\n만코제브 수화제를 물 20L당 20g 뿌립니다.\n')
        ev = sse(self.ask('왜 이래요?', image=PHOTO))
        self.search.assert_not_called()
        self.assertTrue(has_image(self.stream.call_args.args[1][0]['content']))
        self.assertIs(self.stream.call_args.args[0], P.PHOTO_ONLY_SYSTEM)
        done = dict(ev)['done']
        self.assertTrue(done['answer'].startswith(P.PHOTO_ONLY_NOTICE))
        self.assertEqual(done['sources'], [])
        self.assertNotIn('[근거 1]', done['answer'])   # 근거가 없으니 번호도 지운다
        self.assertNotIn('20g', done['answer'])        # 약제 사용량 치환은 그대로 (REQ-CHT-005)
        streamed = ''.join(d['text'] for e, d in ev if e == 'delta')
        self.assertTrue(streamed.startswith(P.PHOTO_ONLY_NOTICE))

    def test_known_crop_without_evidence_falls_back_to_photo_only(self):
        self.complete.return_value = photo_json()
        self.search.return_value = []
        self.stream.side_effect = stream_of('열매에 반점이 보입니다.\n')
        done = dict(sse(self.ask('사과가 이상해요', image=PHOTO)))['done']
        self.search.assert_called_once()
        self.assertTrue(done['answer'].startswith(P.PHOTO_ONLY_NOTICE))

    def test_not_a_crop_photo_gets_guidance_without_answer_llm(self):
        self.complete.return_value = photo_json(is_crop=False, crop=None, symptoms='', queries=[])
        done = dict(sse(self.ask('이거 봐 주세요', image=PHOTO)))['done']
        self.stream.assert_not_called()
        self.search.assert_not_called()
        self.assertEqual((done['intent'], done['answer'], done['sources']), ('병해충', P.PHOTO_NOT_CROP, []))

    def test_unknown_crop_is_asked_once_then_answered_from_photo_only(self):
        """사진만으로 작물을 모르면 한 번 되묻고(need_crop), 되물은 뒤에도 모르면 사진만 보고 답한다"""
        self.complete.return_value = photo_json(crop=None, queries=[])
        first = dict(sse(self.client.post(URL, {'image': PHOTO}, format='json')))['done']
        self.assertEqual((first['answer'], first['need_crop'], first['sources']), (P.PHOTO_ASK_CROP, True, []))
        self.stream.assert_not_called()
        self.search.assert_not_called()

        self.stream.side_effect = stream_of('열매에 얼룩이 보입니다.\n')
        second = dict(sse(self.ask('잘 모르겠어요', image=PHOTO, session_id=first['session_id'])))['done']
        self.assertTrue(second['answer'].startswith(P.PHOTO_ONLY_NOTICE))
        self.assertNotIn('need_crop', second)

    def test_crop_given_after_being_asked_is_used(self):
        self.complete.return_value = photo_json(crop=None, queries=[])
        first = dict(sse(self.client.post(URL, {'image': PHOTO}, format='json')))['done']
        self.complete.return_value = photo_json(crop='배', queries=['배 검은별무늬병'])
        self.stream.side_effect = stream_of('검은별무늬병일 수 있습니다.[근거 1]\n')
        second = dict(sse(self.ask('배', image=PHOTO, session_id=first['session_id'])))['done']
        self.assertEqual(self.search.call_args.kwargs['crop'], '배')
        self.assertNotIn('need_crop', second)
        # 사진 판독에 이전 대화(되물은 말)가 들어간다 → "배"가 작물 이름이라는 것을 안다
        self.assertIn(P.PHOTO_ASK_CROP[:20], self.complete.call_args.args[1][0]['content'][1]['text'])

    def test_selected_item_is_never_asked(self):
        """품목을 고른 채팅(판매 추천 화면 패널)은 작물을 되묻지 않는다"""
        self.complete.return_value = photo_json(crop=None, queries=[])
        self.stream.side_effect = stream_of('탄저병일 수 있습니다.[근거 1]\n')
        done = dict(sse(self.ask('이거 뭐예요', image=PHOTO, item_id=self.apple.item_id)))['done']
        self.assertNotIn('need_crop', done)
        self.assertEqual(self.search.call_args.kwargs['crop'], '사과')

    def test_unclear_photo_asks_for_another_photo(self):
        """작물 사진이지만 흐리거나 멀어 판단하기 어려우면 답하지 않고 다른 사진을 요청한다"""
        self.complete.return_value = photo_json(clear=False)
        done = dict(sse(self.ask('이거 뭐예요', image=PHOTO)))['done']
        self.assertEqual((done['answer'], done['sources']), (P.PHOTO_UNCLEAR, []))
        self.stream.assert_not_called()
        self.search.assert_not_called()

    def test_answer_is_told_to_request_more_photos_when_unsure(self):
        self.complete.return_value = photo_json()
        self.stream.side_effect = stream_of('탄저병일 수 있습니다.[근거 1]\n')
        sse(self.ask('이거 뭐예요', image=PHOTO))
        self.assertIn(P.PHOTO_MORE, self.stream.call_args.args[1][0]['content'])

    def test_photo_skips_rules_and_answer_cache(self):
        """사진 질문은 범위 밖 규칙·같은 질문 캐시를 타지 않는다 (사진마다 답이 다르다)"""
        self.complete.return_value = photo_json()
        self.stream.side_effect = stream_of('탄저병일 수 있습니다.[근거 1]\n')
        for _ in range(2):
            done = dict(sse(self.ask('게임하다 봤는데 이거 뭐예요', image=PHOTO)))['done']
            self.assertEqual((done['intent'], done['cached']), ('병해충', False))
        self.assertEqual(self.stream.call_count, 2)

    def test_invalid_input_is_rejected_before_stream(self):
        for body in ({}, {'message': '  '}, {'image': 'data:image/gif;base64,AAAA'}, {'image': 'https://example.com/a.jpg'},
                     {'image': 'data:image/jpeg;base64,' + 'A' * 1_500_000}):
            res = self.client.post(URL, body, format='json')
            self.assertEqual((res.status_code, res.json()['error']['code']), (400, 'VALIDATION_ERROR'), body.keys())
        self.complete.assert_not_called()
        self.assertFalse(ChatSession.objects.exists())


class PhotoProviderTests(TestCase):
    @override_settings(GMS_KEY='k')
    def test_non_claude_model_rejects_photo_instead_of_dropping_it(self):
        from rag import llm
        messages = [{'role': 'user', 'content': [llm.image_block('image/jpeg', 'AAAA'), {'type': 'text', 'text': 'q'}]}]
        with mock.patch('rag.llm.httpx.post') as post:
            with self.assertRaises(LlmError) as cm:
                llm.complete('s', messages, model='gpt-5')
        self.assertEqual(cm.exception.kind, 'bad_request')
        post.assert_not_called()


class CodexReviewTests(ChatBase):
    """2026-12-13 Codex 리뷰·실사용 지적 6건의 회귀 테스트 (K67)."""
    WEATHER = AgentTests.WEATHER

    def farm(self, user, item, stage='GROWING', volume=None):
        from agent.models import MyFarm
        return MyFarm.objects.create(user=user, item=item, stage=stage, expected_volume_kg=volume)

    # ── 수정 1: 회원 사이에 개인화 답변 캐시를 나누지 않는다 ──
    def test_cache_is_not_shared_between_members_with_different_farms(self):
        """사과를 고른 두 회원(판매 중 / 재배 중)이 같은 질문을 해도 A의 답이 B에게 캐시로 가지 않는다"""
        self.farm(self.user, self.apple, 'SELLING')
        self.farm(self.other, self.apple, 'GROWING')
        self.use([search('사과 저장', '재배')], '판매 중이시니 저장고 온도를 살피세요.[근거 1]\n')
        sse(self.ask('사과 저장은 어떻게 해요?', item_id=self.apple.item_id))
        self.client.force_login(self.other)
        self.use([search('사과 저장', '재배')], '재배 중에는 수확 뒤 저장을 준비합니다.[근거 1]\n')
        done = dict(sse(self.ask('사과 저장은 어떻게 해요?', item_id=self.apple.item_id)))['done']
        self.assertFalse(done['cached'])
        self.assertNotIn('판매 중이시니', done['answer'])
        self.assertIn('재배 중에는', done['answer'])

    def test_members_without_farms_still_share_general_answers(self):
        self.use([search()], ANSWER)
        sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        self.client.force_login(self.other)
        self.assertTrue(dict(sse(self.ask('사과 열매 반점', item_id=self.apple.item_id)))['done']['cached'])

    def test_answer_is_not_cached_when_a_personal_tool_was_tried(self):
        """개인화 도구가 빈 결과를 돌려줬어도(받은 알림 없음) 시도했다면 저장하지 않는다"""
        for _ in range(2):
            self.use([search(), ('alerts', {})], ANSWER)
            self.assertFalse(dict(sse(self.ask('사과 열매 반점', item_id=self.apple.item_id)))['done']['cached'])

    def test_cache_is_not_reused_on_another_day_or_from_the_old_key(self):
        import hashlib
        from datetime import date
        self.use([search()], ANSWER)
        with mock.patch('chat.views._today_kst', return_value=date(2026, 12, 13)):
            sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        with mock.patch('chat.views._today_kst', return_value=date(2026, 12, 14)):
            self.assertFalse(dict(sse(self.ask('사과 열매 반점', item_id=self.apple.item_id)))['done']['cached'])
        # 수정 전 키(작물|질문)로 저장된 답은 다시 쓰지 않는다
        old = 'chat:answer:' + hashlib.sha256('사과|사과 꽃눈'.encode()).hexdigest()
        cache.set(old, {'intent': '재배', 'answer': '옛 답', 'sources': [], 'guide_links': []}, 60)
        done = dict(sse(self.ask('사과 꽃눈', item_id=self.apple.item_id)))['done']
        self.assertFalse(done['cached'])
        self.assertNotIn('옛 답', done['answer'])

    # ── 수정 2: 유효한 인용이 없는 답은 버린다 ──
    def test_answer_without_valid_citation_is_discarded_everywhere(self):
        for text in ('사과 열매솎기는 4월 초에 하세요.[근거 99]\n', '사과 열매솎기는 4월 초에 하세요.\n'):
            cache.clear()
            self.search.return_value = EVIDENCE[:1]
            self.use([search('사과 열매솎기', '재배')], text)
            ev = sse(self.ask('사과 열매솎기 언제 해요?', item_id=self.apple.item_id))
            done = dict(ev)['done']
            self.assertTrue(done['answer'].startswith(P.NOT_FOUND), text)
            self.assertEqual(done['sources'], [])
            self.assertNotIn('4월 초', ''.join(d['text'] for e, d in ev if e == 'delta'))   # 화면
            self.assertNotIn('4월 초', ChatMessage.objects.get(pk=done['message_id']).content)   # 저장된 대화
            again = dict(sse(self.ask('사과 열매솎기 언제 해요?', item_id=self.apple.item_id)))['done']   # 캐시
            self.assertFalse(again['cached'])
            self.assertNotIn('4월 초', again['answer'])

    def test_text_is_held_until_the_first_valid_citation(self):
        """정상 답은 그대로 스트리밍한다: 인용이 나온 줄부터 앞에 모아 둔 줄과 함께 내보낸다"""
        text = '열매에 반점이 생기는 병입니다.\n탄저병일 수 있습니다.[근거 1]\n비가 잦으면 늘어납니다.[근거 2]\n'
        self.use([search()], text)
        ev = sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        deltas = [d['text'] for e, d in ev if e == 'delta']
        self.assertEqual(''.join(deltas), text)
        self.assertGreater(len(deltas), 1)
        self.assertIn('[근거 1]', deltas[0])

    def test_uncited_text_gives_way_to_the_ask_notice(self):
        """되물을 문구가 있는데 답에 인용이 없으면 정해진 되묻기 문구를 보낸다"""
        self.use([('weather', {}), sale(crop='사과')], '날씨가 추워집니다.\n')
        with mock.patch('agent.tools.weather', return_value=self.WEATHER):
            done = dict(sse(self.ask('한파라는데 사과 언제 팔까?')))['done']
        self.assertEqual(done['answer'], P.ASK_VOLUME.format(crop_eul='사과를'))

    # ── 수정 3: 내 농사에 등록한 물량을 판매 상담에 쓴다 ──
    def ask_sale(self, question, *calls, text='토요일 전에 천안에 파세요.[근거 1][근거 2]\n', **extra):
        self.use([('weather', {}), *calls], text)
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec, \
                mock.patch('agent.tools.weather', return_value=self.WEATHER):
            return rec, dict(sse(self.ask(question, **extra)))['done']

    def test_registered_volume_is_used_for_weather_and_sale_question(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        rec, done = self.ask_sale('내 사과 이번 주 날씨 보고 언제 어디에 파는 게 좋을까?', sale(crop='사과'))
        self.assertEqual(rec.call_args.args[2], 500)
        self.assertNotIn('얼마나 파실', done['answer'])
        self.assertEqual((done['intent'], [s['source_type'] for s in done['sources']]), ('종합', ['weather', 'recommendation']))
        self.assertIn('내 농사에 등록한 물량 500kg 기준', done['answer'])
        self.assertEqual(done['recommendation']['volume_kg'], 500)

    def test_volume_said_by_user_wins_over_registered_volume(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        for call in (sale(crop='사과', volume_kg=300), sale(crop='사과')):   # LLM이 물량을 빠뜨려도 질문의 값을 쓴다
            rec, done = self.ask_sale('내 사과 300kg 이번 주 날씨 보고 언제 팔까?', call)
            self.assertEqual(rec.call_args.args[2], 300)
            self.assertNotIn('등록한 물량', done['answer'])

    def test_asks_volume_when_neither_talk_nor_farm_has_it(self):
        self.farm(self.user, self.apple, 'SELLING')          # 물량 없이 등록
        self.farm(self.user, self.pear, 'SELLING', 700)      # 다른 품목의 물량
        self.farm(self.other, self.apple, 'SELLING', 900)    # 다른 회원의 물량
        self.use([sale(crop='사과')])
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec:
            done = dict(sse(self.ask('내 사과 언제 어디에 팔까?')))['done']
        rec.assert_not_called()
        self.assertEqual(done['answer'], P.ASK_VOLUME.format(crop_eul='사과를'))

    def test_volume_made_up_by_llm_is_not_trusted(self):
        """사용자가 말한 적 없는 물량(LLM이 지어냈거나 상담 안내문의 예시 500kg)은 쓰지 않고 되묻는다"""
        self.use([sale(crop='사과')])
        first = dict(sse(self.ask('사과 어디서 팔까?')))['done']
        self.assertIn('예: 500kg', first['answer'])
        self.use([sale(crop='사과', volume_kg=500)], '천안.[근거 1]\n')
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec:
            done = dict(sse(self.ask('다음 주에 팔고 싶어', session_id=first['session_id'])))['done']
        rec.assert_not_called()
        self.assertEqual(done['answer'], P.ASK_VOLUME.format(crop_eul='사과를'))

    def test_volume_units_in_user_words(self):
        for text, kg in (('500kg', 500), ('1,200 kg 정도', 1200), ('1.5톤', 1500), ('300킬로', 300), ('20상자', None)):
            self.assertEqual(agent_tools.said_volumes(text), [kg] if kg else [], text)

    def test_weather_evidence_says_where_the_forecast_ends(self):
        fake = self.use([('weather', {})], '내일은 춥습니다.[근거 1]\n')
        with mock.patch('agent.tools.weather', return_value=self.WEATHER):
            sse(self.ask('이번 주 날씨 어때?'))
        self.assertIn('그 뒤 날씨는 알 수 없다', fake.results[0])

    # ── 수정 4: 특정 농작업의 시기를 전체 일정에서 찾는다 ──
    def test_named_task_is_found_in_the_whole_schedule(self):
        from farming.models import FarmSchedule
        for task, sm, em in (('꽃솎기, 열매솎기', 5, 5), ('전정', 1, 12), ('수확', 9, 10)):
            FarmSchedule.objects.create(item=self.apple, task_name=task, stage='생육과정(주요농작업)',
                                        start_month=sm, start_period='상', end_month=em, end_period='하')
        fake = self.use([('farm_schedule', {'crop': '사과', 'task': '열매솎기'}), search('사과 열매솎기 방법', '재배')],
                        '열매솎기는 5월 상순~5월 하순에 합니다.[근거 1]\n')
        done = dict(sse(self.ask('사과 열매솎기는 언제 어떻게 해?')))['done']
        self.assertIn('- 꽃솎기, 열매솎기: 5월 상순~5월 하순', fake.results[0])
        self.assertNotIn('수확', fake.results[0])
        self.assertEqual(done['sources'][0]['source_type'], 'farm_schedule')
        # 일정에 없는 이름이면 전체 농작업 목록을 준다 (다른 이름으로 적힌 작업을 찾을 수 있게)
        fake = self.use([('farm_schedule', {'crop': '사과', 'task': '적과'})], '답.[근거 1]\n')
        sse(self.ask('사과 적과는 언제 해?'))
        self.assertIn("'적과'라는 이름의 작업은 일정에 없다", fake.results[0])
        self.assertIn('- 수확: 9월 상순~10월 하순', fake.results[0])

    # ── 수정 5: 끝낸 할 일은 추천하지 않는다 ──
    def todos(self, done_b=False):
        from agent.models import DailyBrief, DailyTodo
        from prices.views import _today_kst
        brief = DailyBrief.objects.create(farm=self.farm(self.user, self.apple), brief_date=_today_kst(), status='OK',
                                          summary='관수 시설을 보온하고 나무 밑동을 보호하세요', trigger='DAILY')
        DailyTodo.objects.create(brief=brief, position=1, title='관수 시설을 보온하세요', reason='최저 -2도입니다.', sources=[],
                                 done_at=timezone.now())
        DailyTodo.objects.create(brief=brief, position=2, title='나무 밑동을 보호하세요', reason='한파가 옵니다.', sources=[],
                                 done_at=timezone.now() if done_b else None)

    def test_finished_todo_is_not_given_for_what_to_do_questions(self):
        self.todos()
        fake = self.use([('my_todos', {})], '나무 밑동을 보호하세요.[근거 1]\n')
        sse(self.ask('오늘 내가 뭐부터 하면 돼?'))
        self.assertIn('- 아직 안 함: 나무 밑동을 보호하세요', fake.results[0])
        self.assertNotIn('관수 시설', fake.results[0])   # 끝낸 일도, 끝내기 전에 쓴 요약도 넣지 않는다
        self.assertIn('끝낸 일 1건', fake.results[0])

    def test_all_finished_says_nothing_is_left(self):
        self.todos(done_b=True)
        fake = self.use([('my_todos', {})], '오늘 남은 할 일이 없습니다.[근거 1]\n')
        sse(self.ask('오늘 내가 뭐부터 하면 돼?'))
        self.assertIn('오늘 할 일을 모두 끝냈다. 남은 할 일이 없다', fake.results[0])
        self.assertNotIn('관수 시설', fake.results[0])
        self.assertNotIn('나무 밑동', fake.results[0])

    def test_finished_todos_are_shown_when_asked_for(self):
        self.todos()
        fake = self.use([('my_todos', {'include_done': True})], '관수 시설 보온을 끝내셨습니다.[근거 1]\n')
        sse(self.ask('오늘 내가 끝낸 일이 뭐야?'))
        self.assertIn('- 끝냄: 관수 시설을 보온하세요 / 왜 오늘인지: 최저 -2도입니다.', fake.results[0])
        self.assertIn('- 아직 안 함: 나무 밑동을 보호하세요', fake.results[0])

    # ── 2026-12-13 Codex 2차 리뷰 ──
    # P1-1: 포장 단위·차량 크기·잘못 적은 숫자를 팔 물량으로 읽지 않는다
    def test_package_weight_truck_capacity_and_bad_number_are_not_sale_volume(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        for question, llm_volume in (('사과 10kg짜리 30상자 언제 팔까?', 10), ('사과 10kg짜리 30상자 언제 팔까?', 300),
                                     ('2톤 트럭으로 사과 팔까?', 2000), ('사과 1,5톤 언제 팔까?', 1500),
                                     ('사과 30상자 언제 팔까?', None)):
            cache.clear()
            rec, done = self.ask_sale(question, sale(crop='사과', **({'volume_kg': llm_volume} if llm_volume else {})),
                                      text='춥습니다.\n')
            rec.assert_not_called()
            self.assertEqual(done['answer'], P.ASK_TOTAL_VOLUME.format(crop_eul='사과를'), question)

    def test_multiple_volumes_do_not_use_the_first(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        rec, _ = self.ask_sale('사과 300kg 말고 200kg 언제 팔까?', sale(crop='사과', volume_kg=200))
        self.assertEqual(rec.call_args.args[2], 200)
        for call in (sale(crop='사과'), sale(crop='사과', volume_kg=250)):   # 어느 쪽인지 모르면 첫 값을 쓰지 않고 되묻는다
            rec, done = self.ask_sale('사과 300kg 말고 200kg 언제 팔까?', call, text='춥습니다.\n')
            rec.assert_not_called()
            self.assertEqual(done['answer'], P.ASK_TOTAL_VOLUME.format(crop_eul='사과를'))

    def test_clear_volume_forms_are_still_read(self):
        for text, kg in (('500kg', [500]), ('500킬로', [500]), ('1.5톤', [1500]), ('1.5t', [1500]), ('1,200.5kg', [1200.5]),
                         ('2톤 트럭으로 500kg', [500]), ('10kg짜리 30상자', []), ('2톤 트럭', []), ('1,5톤', []), ('12,34kg', [])):
            self.assertEqual(agent_tools.said_volumes(text), kg, text)

    # P1-2: 이전 대화의 다른 품목 물량을 가져오지 않는다
    def after(self, first, question, call):
        session = dict(sse(self.ask(first)))['done']['session_id']
        self.use([call], '천안.[근거 1]\n')
        with mock.patch('chat.views._recommend', return_value=FAKE_RECOMMEND) as rec:
            sse(self.ask(question, session_id=session))
        return rec.call_args.args[2]

    def test_previous_other_crop_volume_is_ignored(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        self.assertEqual(self.after('배 700kg 얼마야?', '사과 언제 팔까?', sale(crop='사과', volume_kg=700)), 500)

    def test_previous_same_crop_volume_is_preserved(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        self.assertEqual(self.after('사과 300kg 팔려고 해', '언제 어디에 팔까?', sale(crop='사과', volume_kg=300)), 300)

    # P1-3: 줄이 바뀐 인용은 인용이 아니다. 실제로 있는 근거 번호가 나와야 화면에 내보낸다
    def stream_chunks(self, chunks):
        def gen(system, messages, tools, execute, **kw):
            yield 'round', result(), 1
            yield 'tool', *search()
            execute(*search())
            yield 'tool_done', *search()
            for ch in chunks:
                yield 'delta', ch
            yield 'round', result(''.join(chunks), 100, 50), 0
        cache.clear()
        self.search.return_value = EVIDENCE[:1]
        self.agent.side_effect = gen
        ev = sse(self.ask('사과 열매 반점', item_id=self.apple.item_id))
        return ev, ''.join(d['text'] for e, d in ev if e == 'delta'), dict(ev)['done']

    def test_invalid_multiline_citation_never_streams(self):
        for chunks in (['조언[근거\n', '99]\n'], ['조언[근거\n', '1]\n'], ['조언[근거 99]\n'], ['근거 없는 조언\n']):
            ev, shown, done = self.stream_chunks(chunks)
            self.assertNotIn('조언', shown, chunks)
            self.assertTrue(shown.startswith(P.NOT_FOUND), chunks)
            self.assertEqual(done['sources'], [])
            self.assertNotIn('조언', ChatMessage.objects.get(pk=done['message_id']).content)
            self.assertFalse(self.stream_chunks(chunks)[2]['cached'])

    def test_valid_citation_split_across_chunks(self):
        for chunks in (['조언[근', '거 1]\n'], ['조언[근거 ', '1]\n'], ['앞줄\n', '뒷줄[근거 1]\n']):
            ev, shown, done = self.stream_chunks(chunks)
            self.assertEqual(shown, ''.join(chunks), chunks)
            self.assertEqual([s['n'] for s in done['sources']], [1])
            self.assertNotIn('reset', [e for e, _ in ev])

    # P2-1: 등록 물량 안내는 그 물량으로 한 판매 추천 계산을 답에 썼을 때만, 한 번만 붙인다
    def test_no_volume_note_without_forecast(self):
        self.farm(self.user, self.pear, 'SELLING', 500)
        self.use([sale(crop='배')], '천안이 높습니다.[근거 1]\n')
        plain = (200, {'forecast_available': False, 'market_comparison': [{'market_name': '천안', 'avg_price': 3000}]},
                 {'date': '2026-12-11'})
        with mock.patch('chat.views._recommend', return_value=plain):
            done = dict(sse(self.ask('배 어디서 팔까?')))['done']
        self.assertIn('천안이 높습니다', done['answer'])
        self.assertNotIn('등록한 물량', done['answer'])

    def test_no_volume_note_when_sale_evidence_not_cited(self):
        self.farm(self.user, self.apple, 'SELLING', 500)
        _, done = self.ask_sale('내 사과 이번 주 날씨 보고 언제 팔까?', sale(crop='사과'), text='이번 주는 춥습니다.[근거 1]\n')
        self.assertNotIn('등록한 물량', done['answer'])
        _, done = self.ask_sale('내 사과 이번 주 날씨 보고 언제 어디에 팔까?', sale(crop='사과'), sale(crop='사과'),
                                text='천안에 파세요.[근거 2][근거 3]\n')
        self.assertEqual(done['answer'].count('등록한 물량'), 1)

"""대화 삭제 테스트 (REQ-CHT-008, REQ-NFR-008).

EraseFlowTests: 한 연결에서 순서대로 확인하는 테스트.
EraseConcurrencyTests: 스레드마다 DB 연결을 따로 열어 실제 MySQL 행 잠금을 확인하는 테스트. 요청 순서는 Event·Barrier로 맞춘다.
"""
import threading
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Sum
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import UserProfile
from chat import service
from chat.limits import used_today
from chat.models import ChatMessage, ChatSession
from chat.tests import ANSWER, EVIDENCE, URL, ChatBase, agent, search, sse

WAIT = 20   # 신호를 기다리는 최대 시간(초). 정상이면 바로 온다


def session_url(session):
    return f'/api/chat/sessions/{session.id}'


def texts(session):
    """대화에 남은 글 [(역할, 글, 출처)]"""
    return [(m.role, m.content, m.sources) for m in ChatMessage.objects.filter(session=session).order_by('id')]


class EraseFlowTests(ChatBase):
    def talk(self, user=None):
        s = ChatSession.objects.create(user=user or self.user, title='사과 반점')
        ChatMessage.objects.create(session=s, role='user', content='사과 반점')
        ChatMessage.objects.create(session=s, role='assistant', content='탄저병', intent='병해충', sources=[{'n': 1}],
                                   input_tokens=110, output_tokens=55, latency_ms=30)
        return s

    def test_delete_returns_empty_204_and_keeps_only_usage(self):
        s = self.talk()
        res = self.client.delete(session_url(s))
        self.assertEqual((res.status_code, res.content), (204, b''))
        s.refresh_from_db()
        self.assertEqual(s.title, '')
        self.assertIsNotNone(s.deleted_at)
        self.assertEqual(texts(s), [('user', '', []), ('assistant', '', [])])
        # 남는 값: 상담 유형·토큰·응답 시간 (개인정보처리방침 3절에 적은 것)
        a = ChatMessage.objects.get(session=s, role='assistant')
        self.assertEqual((a.intent, a.input_tokens, a.output_tokens, a.latency_ms), ('병해충', 110, 55, 30))

    def test_deleted_session_is_gone_from_list_and_total(self):
        gone, kept = self.talk(), self.talk()
        self.client.delete(session_url(gone))
        body = self.client.get('/api/chat/sessions').json()
        self.assertEqual(([r['id'] for r in body['data']], body['meta']['total']), ([kept.id], 1))

    def test_deleting_twice_is_404_and_keeps_first_time_and_usage(self):
        s = self.talk()
        self.assertEqual(self.client.delete(session_url(s)).status_code, 204)
        first = ChatSession.objects.get(pk=s.pk).deleted_at
        self.assertEqual(self.client.delete(session_url(s)).status_code, 404)
        self.assertFalse(s.erase())   # 지우기 전에 읽어 둔 객체로 다시 지워도 바꾸지 않는다
        self.assertEqual(ChatSession.objects.get(pk=s.pk).deleted_at, first)
        self.assertEqual(ChatMessage.objects.filter(session=s, role='user').count(), 1)
        self.assertEqual(ChatMessage.objects.filter(session=s).aggregate(n=Sum('input_tokens'))['n'], 110)

    def test_others_session_is_404_everywhere(self):
        s = self.talk(self.other)
        self.assertEqual(self.client.get(session_url(s)).status_code, 404)
        self.assertEqual(self.client.delete(session_url(s)).status_code, 404)
        self.assertEqual(self.ask('이어서', session_id=s.id).status_code, 404)
        self.assertEqual(texts(s), [('user', '사과 반점', []), ('assistant', '탄저병', [{'n': 1}])])
        self.agent.assert_not_called()

    def test_question_to_deleted_session_costs_nothing(self):
        s = self.talk()
        self.client.delete(session_url(s))
        before = self.client.get('/api/users/me').json()['data']['chat_remaining_today']
        res = self.ask('이어서', session_id=s.id)
        self.assertEqual((res.status_code, res.json()['error']['code']), (404, 'NOT_FOUND'))
        self.assertEqual(self.client.get('/api/users/me').json()['data']['chat_remaining_today'], before)
        self.agent.assert_not_called()

    def test_21st_question_is_still_limited_after_delete(self):
        s = ChatSession.objects.create(user=self.user, title='t')
        ChatMessage.objects.bulk_create([ChatMessage(session=s, role='user', content='q') for _ in range(20)])
        self.assertEqual(self.client.delete(session_url(s)).status_code, 204)
        self.assertEqual(self.ask('사과 반점').status_code, 429)
        self.user.is_staff = True   # 관리자는 한도가 없다
        self.user.save()
        self.use([search()], ANSWER)
        self.assertEqual(self.ask('사과 반점').status_code, 200)

    def test_delete_while_answer_is_streaming_keeps_only_usage(self):
        """답변을 받는 중 다른 탭에서 지움: 스트림은 끝까지 오지만 글은 저장하지 않는다"""
        self.use([search()], ANSWER)
        stream = iter(self.ask('사과 열매 반점').streaming_content)
        self.assertIn(b'event: session', next(stream))
        s = ChatSession.objects.get(user=self.user)
        self.assertEqual(self.client.delete(session_url(s)).status_code, 204)
        self.assertIn(b'event: done', b''.join(stream))
        self.assertEqual(texts(s), [('user', '', []), ('assistant', '', [])])
        a = ChatMessage.objects.get(session=s, role='assistant')
        self.assertEqual((a.input_tokens, a.output_tokens), (110, 55))
        self.assertIsNotNone(a.latency_ms)

    def test_shared_answer_cache_survives_delete_without_member_or_question(self):
        """같은 질문 캐시는 회원들이 함께 쓴다. 대화를 지워도 24시간 남고, 회원·질문 원문은 들어 있지 않다"""
        self.use([search()], ANSWER)
        question = '사과 열매 반점이 뭔가요'
        with mock.patch.object(service.cache, 'set', wraps=cache.set) as saved:
            sid = dict(sse(self.ask(question)))['done']['session_id']
        (key, value, seconds), _ = saved.call_args
        self.assertEqual(seconds, timedelta(hours=24).total_seconds())
        self.assertEqual(set(value), {'intent', 'answer', 'sources', 'guide_links'})
        self.assertNotIn(question, key + str(value))
        self.client.delete(f'/api/chat/sessions/{sid}')
        self.assertTrue(dict(sse(self.ask(question)))['done']['cached'])

    def test_withdraw_deletes_erased_sessions_too(self):
        erased, others = self.talk(), self.talk(self.other)
        self.talk()
        self.client.delete(session_url(erased))
        wrong = self.client.delete('/api/users/me', {'password': 'x'}, format='json')
        self.assertEqual((wrong.status_code, ChatSession.objects.count()), (401, 3))
        res = self.client.delete('/api/users/me', {'password': 'pw12345678!'}, format='json')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(list(ChatSession.objects.all()), [others])   # 다른 회원의 대화는 그대로
        self.assertFalse(ChatMessage.objects.exclude(session=others).exists())
        others.delete()
        self.assertFalse(ChatSession.objects.exists() or ChatMessage.objects.exists())


class DiscardTests(TestCase):
    """임시 대화 정리(discard)는 회원이 지우는 것(erase)과 달리 행까지 없애 한도를 돌려준다"""

    def test_removes_only_that_session_and_is_safe_to_repeat(self):
        user = User.objects.create_user('farmer', password='pw12345678!')
        temp, kept = (ChatSession.objects.create(user=user, title=t) for t in ('임시', '남김'))
        for s in (temp, kept):
            ChatMessage.objects.create(session=s, role='user', content='질문')
        self.assertEqual(used_today(user), 2)
        stale = ChatSession.objects.get(pk=temp.pk)
        temp.discard()
        self.assertEqual(used_today(user), 1)
        stale.discard()   # 다른 요청이 이미 지운 대화
        self.assertEqual(list(ChatSession.objects.all()), [kept])
        self.assertEqual(ChatMessage.objects.get().session, kept)
        kept.erase()
        self.assertEqual(used_today(user), 1)


class EraseConcurrencyTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != 'mysql':
            self.skipTest('MySQL 행 잠금이 필요하다')
        cache.clear()
        self.user = User.objects.create_user('farmer', password='pw12345678!')
        UserProfile.objects.create(user=self.user, sido='충남', sigungu='천안시')
        self.session = ChatSession.objects.create(user=self.user, title='사과')
        for target, kw in (('rag.retrieve.search', {'return_value': EVIDENCE}),
                           ('rag.llm.stream_tools', {'side_effect': agent([search()], ANSWER)})):
            p = mock.patch(target, **kw)
            self.llm = p.start()   # 마지막 것 = stream_tools
            self.addCleanup(p.stop)
        self.errors = []

    # ── 도구: 스레드 하나 = DB 연결 하나 ──
    def start(self, job, before_write=None):
        """job을 새 연결에서 돌린다. before_write: 대화 행을 잠그거나 메시지를 넣는 SQL을 보내기 직전에 켜는 신호"""
        out = {}

        def signal(execute, sql, params, many, context):
            if before_write and (('chat_session' in sql and 'FOR UPDATE' in sql) or 'INSERT INTO `chat_message`' in sql):
                before_write.set()
            return execute(sql, params, many, context)

        def run():
            try:
                with connection.execute_wrapper(signal):
                    out['result'] = job()
            except Exception as exc:   # noqa: BLE001 — 스레드 안 예외를 테스트로 넘긴다
                self.errors.append(exc)
            finally:
                connection.close()
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t, out

    def finish(self, *threads):
        for t in threads:
            t.join(WAIT)
            self.assertFalse(t.is_alive(), '스레드가 끝나지 않았다 (교착)')
        self.assertEqual(self.errors, [])

    def client_(self):
        c = APIClient()
        c.force_login(self.user)
        return c

    def asker(self):
        c = self.client_()

        def job():
            res = c.post(URL, {'message': '비밀 질문', 'session_id': self.session.id}, format='json')
            if res.status_code == 200:
                sse(res)
            return res.status_code
        return job

    def deleter(self):
        c = self.client_()
        return lambda: c.delete(session_url(self.session)).status_code

    def erase_and_hold(self, erased, commit):
        """지운 뒤 커밋하지 않고 기다린다 → 그동안 다른 연결은 아직 지워지지 않은 대화를 본다"""
        with transaction.atomic():
            self.session.erase()
            erased.set()
            if not commit.wait(WAIT):
                raise AssertionError('다른 요청이 쓰기까지 오지 않았다')

    # ── 순서별 ──
    def test_delete_then_question(self):
        """삭제가 먼저: 이미 대화를 확인한 요청이라도 질문을 저장하지 않고 404, 한도·LLM을 쓰지 않는다"""
        erased, writing = threading.Event(), threading.Event()
        t1, _ = self.start(lambda: self.erase_and_hold(erased, writing))
        self.assertTrue(erased.wait(WAIT))
        t2, asked = self.start(self.asker(), before_write=writing)
        self.finish(t1, t2)
        self.assertEqual(texts(self.session), [])
        self.assertEqual(asked['result'], 404)
        self.llm.assert_not_called()

    def test_question_then_delete(self):
        """질문 저장이 먼저: 삭제는 저장이 끝날 때까지 기다렸다가 그 질문까지 비운다. 쓴 한도는 그대로"""
        from chat import views
        locked, release, deleting = threading.Event(), threading.Event(), threading.Event()
        ask, delete = self.asker(), self.deleter()   # 로그인은 회원 행을 고치므로(last_login) 행이 잠기기 전에 해 둔다

        def hold(user):   # 질문 저장 트랜잭션 안에서 멈춘다
            locked.set()
            release.wait(WAIT)
            return False
        with mock.patch.object(views, 'over_limit', side_effect=hold):
            t1, asked = self.start(ask)
            self.assertTrue(locked.wait(WAIT))
            t2, deleted = self.start(delete, before_write=deleting)
            self.assertTrue(deleting.wait(WAIT))
            t2.join(0.5)
            waited = t2.is_alive()   # 대화 행이 잠겨 있어 삭제가 끝날 수 없다
            release.set()
            self.finish(t1, t2)
        self.assertTrue(waited)
        self.assertEqual((asked['result'], deleted['result']), (200, 204))
        self.assertTrue(all((content, sources) == ('', []) for _, content, sources in texts(self.session)))
        self.assertEqual(ChatMessage.objects.filter(session=self.session, role='user').count(), 1)

    def test_delete_then_answer(self):
        erased, writing = threading.Event(), threading.Event()
        t1, _ = self.start(lambda: self.erase_and_hold(erased, writing))
        self.assertTrue(erased.wait(WAIT))
        stale = ChatSession.objects.get(pk=self.session.pk)
        self.assertIsNone(stale.deleted_at)
        t2, _ = self.start(lambda: stale.add_answer(content='답', sources=[{'n': 1}], input_tokens=7, latency_ms=3),
                           before_write=writing)
        self.finish(t1, t2)
        self.assertEqual(texts(self.session), [('assistant', '', [])])
        a = ChatMessage.objects.get(session=self.session)
        self.assertEqual((a.input_tokens, a.latency_ms), (7, 3))

    def test_answer_then_delete(self):
        saved, deleting = threading.Event(), threading.Event()

        def answer_and_hold():
            with transaction.atomic():
                self.session.add_answer(content='답', sources=[{'n': 1}], input_tokens=7)
                saved.set()
                if not deleting.wait(WAIT):
                    raise AssertionError('삭제가 잠금까지 오지 않았다')
        t1, _ = self.start(answer_and_hold)
        self.assertTrue(saved.wait(WAIT))
        t2, deleted = self.start(self.deleter(), before_write=deleting)
        self.finish(t1, t2)
        self.assertEqual(deleted['result'], 204)
        self.assertEqual(texts(self.session), [('assistant', '', [])])

    def test_two_deletes_at_once(self):
        """둘 다 대화를 확인한 뒤 동시에 지워도 하나만 204"""
        both, real = threading.Barrier(2, timeout=WAIT), ChatSession.erase

        def erase(session):
            both.wait()
            return real(session)
        with mock.patch.object(ChatSession, 'erase', erase):
            t1, a = self.start(self.deleter())
            t2, b = self.start(self.deleter())
            self.finish(t1, t2)
        self.assertEqual(sorted([a['result'], b['result']]), [204, 404])

    @override_settings(LLM_DAILY_LIMIT=1)
    def test_two_questions_at_once_do_not_pass_limit_together(self):
        """대화 행을 함께 잠가도 회원별 동시 요청 한도 검사는 그대로"""
        from chat import views
        both, real = threading.Barrier(2, timeout=WAIT), views.lock_member

        def lock_together(user):
            both.wait()
            real(user)
        with mock.patch.object(views, 'lock_member', lock_together):
            t1, a = self.start(self.asker())
            t2, b = self.start(self.asker())
            self.finish(t1, t2)
        self.assertEqual(sorted([a['result'], b['result']]), [200, 429])
        self.assertEqual(ChatMessage.objects.filter(session=self.session, role='user').count(), 1)

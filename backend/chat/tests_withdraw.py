"""회원 탈퇴와 채팅 요청이 겹칠 때 (REQ-USR-004, REQ-CHT-008). 실제 MySQL 행 잠금과 실제 API 경로로 확인한다.

두 요청을 서로 다른 DB 연결(스레드)에서 돌리고, 정해 둔 SQL 앞뒤에서만 멈춰 순서를 맞춘다.
테스트가 잠금을 따로 잡지는 않는다. 그래서 교착이 나면 서비스 코드의 잠금 순서 때문이다.
"""
import re
import threading
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from accounts.models import UserProfile
from chat.models import ChatMessage, ChatSession
from chat.tests import ANSWER, EVIDENCE, URL, agent, search, sse

WAIT = 20
PASSWORD = 'pw12345678!'
SQL_RE = re.compile(r'^\s*(SELECT|INSERT INTO|UPDATE|DELETE FROM)\b.*?`(\w+)`', re.S)


def kind(sql):
    """SQL → 'DELETE FROM chat_session', 'LOCK auth_user'처럼 종류와 테이블만 (값은 보지 않는다)"""
    m = SQL_RE.match(sql)
    if not m:
        return sql.split()[0]
    verb, table = m.groups()
    if verb == 'SELECT':
        table = re.search(r'FROM `(\w+)`', sql).group(1)
        verb = 'LOCK' if 'FOR UPDATE' in sql else 'SELECT'
    return f'{verb} {table}'


class Step:
    """이름 붙은 SQL 앞(before)이나 뒤(after)에서 reached를 켜고 go를 기다린다. go가 이미 켜져 있으면 멈추지 않는다."""

    def __init__(self, sql, when='before', stop=True):
        self.sql, self.when = sql, when
        self.reached, self.go = threading.Event(), threading.Event()
        if not stop:
            self.go.set()

    def hit(self):
        if not self.reached.is_set():
            self.reached.set()
            if not self.go.wait(WAIT):
                raise AssertionError(f'{self.sql} {self.when}에서 신호를 받지 못했다')


class WithdrawConcurrencyTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != 'mysql':
            self.skipTest('MySQL 행 잠금이 필요하다')
        cache.clear()
        self.user = User.objects.create_user('farmer', password=PASSWORD)
        UserProfile.objects.create(user=self.user, sido='충남', sigungu='천안시')
        self.session = ChatSession.objects.create(user=self.user, title='사과')
        ChatMessage.objects.create(session=self.session, role='user', content='앞 질문')
        ChatMessage.objects.create(session=self.session, role='assistant', content='앞 답변')
        for target, kw in (('rag.retrieve.search', {'return_value': EVIDENCE}),
                           ('rag.llm.stream_tools', {'side_effect': agent([search()], ANSWER)})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def start(self, job, *steps):
        """job을 새 연결에서 돌린다. out: result(응답 상태나 SSE 이벤트 이름), error(예외), sql(실행 순서)"""
        out = {'sql': []}

        def wrapper(execute, sql, params, many, context):
            name = kind(sql)
            for s in steps:
                if s.sql == name and s.when == 'before':
                    s.hit()
            out['sql'].append(name)
            result = execute(sql, params, many, context)
            for s in steps:
                if s.sql == name and s.when == 'after':
                    s.hit()
            return result

        def run():
            try:
                with connection.execute_wrapper(wrapper):
                    out['result'] = job()
            except Exception as exc:   # noqa: BLE001 — 스레드 안 예외를 테스트로 넘긴다
                out['error'] = exc
            finally:
                connection.close()
        out['thread'] = threading.Thread(target=run, daemon=True)
        out['thread'].start()
        return out

    def finish(self, *outs):
        for o in outs:
            o['thread'].join(WAIT * 2)
            self.assertFalse(o['thread'].is_alive(), '스레드가 끝나지 않았다')

    def client_(self):
        c = APIClient(raise_request_exception=False)
        c.force_login(self.user)
        return c

    def withdraw(self):
        c = self.client_()
        return lambda: c.delete('/api/users/me', {'password': PASSWORD}, format='json').status_code

    def ask(self, new=False):
        c = self.client_()
        body = {'message': '질문'} if new else {'message': '질문', 'session_id': self.session.id}

        def job():
            res = c.post(URL, body, format='json')
            return [name for name, _ in sse(res)][-1] if res.status_code == 200 else res.status_code
        return job

    def erase(self):
        c = self.client_()
        return lambda: c.delete(f'/api/chat/sessions/{self.session.id}').status_code

    def answer(self):
        s = self.session
        return lambda: s.add_answer(content='답', sources=[]) is not None

    def left(self):
        return User.objects.count(), ChatSession.objects.count(), ChatMessage.objects.count()

    def cross(self, job, job_step, leave_step):
        """job이 job_step에서 멈춘 사이 탈퇴가 leave_step까지 가면 job을 풀어 준다 (탈퇴가 먼저 막히면 0.5초 뒤 푼다)"""
        leave = self.withdraw()
        a = self.start(job, job_step)
        self.assertTrue(job_step.reached.wait(WAIT))
        b = self.start(leave, leave_step)
        leave_step.reached.wait(0.5)
        job_step.go.set()
        self.finish(a, b)
        return a, b

    def assert_all_gone(self, withdrawn):
        self.assertIsNone(withdrawn.get('error'))
        self.assertEqual(withdrawn['result'], 204)
        self.assertEqual(self.left(), (0, 0, 0))

    # ── 채팅 요청이 먼저 잠금: 탈퇴가 기다렸다가 그사이 저장한 것까지 지운다 ──
    # 고치기 전에는 여기 네 경우에서 교착(1213)으로 채팅 요청이 500이거나, FK 오류(1451)로 탈퇴가 500이고 데이터가 남았다
    def test_question_holds_member_then_withdraw(self):
        a, b = self.cross(self.ask(), Step('LOCK chat_session'), Step('DELETE FROM auth_user', stop=False))
        self.assertIn(a['result'], ('done', 'error'))   # 질문은 저장된다. 답변 저장 전에 탈퇴가 끝나면 error로 끝난다
        self.assert_all_gone(b)

    def test_new_question_holds_member_then_withdraw(self):
        a, b = self.cross(self.ask(new=True), Step('INSERT INTO chat_session'), Step('DELETE FROM auth_user', stop=False))
        self.assertIn(a['result'], ('done', 'error'))
        self.assert_all_gone(b)

    def test_erase_holds_session_then_withdraw(self):
        a, b = self.cross(self.erase(), Step('UPDATE chat_message'), Step('DELETE FROM chat_session', stop=False))
        self.assertEqual(a['result'], 204)
        self.assert_all_gone(b)

    def test_answer_holds_session_then_withdraw(self):
        a, b = self.cross(self.answer(), Step('INSERT INTO chat_message'), Step('DELETE FROM chat_session', stop=False))
        self.assertEqual(a['result'], True)
        self.assert_all_gone(b)

    # ── 탈퇴가 먼저: 뒤에 온 요청은 아무것도 만들지 않고 정해진 응답으로 끝난다 ──
    def withdraw_first(self, job, blocked_at):
        """탈퇴가 회원 행까지 지우고 커밋하기 직전에, 이미 로그인한 요청이 들어와 blocked_at에서 기다린다"""
        held, waiting = Step('DELETE FROM auth_user', 'after'), Step(blocked_at, stop=False)
        b = self.start(self.withdraw(), held)
        self.assertTrue(held.reached.wait(WAIT))
        a = self.start(job, waiting)
        self.assertTrue(waiting.reached.wait(WAIT))
        held.go.set()
        self.finish(a, b)
        self.assertIsNone(a.get('error'))
        self.assert_all_gone(b)
        return a['result']

    def test_withdraw_then_question(self):
        self.assertEqual(self.withdraw_first(self.ask(), 'LOCK auth_user'), 401)

    def test_withdraw_then_new_question(self):
        self.assertEqual(self.withdraw_first(self.ask(new=True), 'LOCK auth_user'), 401)

    def test_withdraw_then_erase(self):
        self.assertEqual(self.withdraw_first(self.erase(), 'LOCK chat_session'), 404)

    def test_withdraw_then_answer(self):
        self.assertEqual(self.withdraw_first(self.answer(), 'LOCK chat_session'), False)

    def test_withdraw_while_answer_is_streaming(self):
        """답변을 만드는 중 탈퇴: 스트림은 error로 끝나고 대화를 다시 만들지 않는다. 예상한 일이라 오류 로그를 남기지 않는다"""
        res = self.client_().post(URL, {'message': '질문'}, format='json')
        stream = iter(res.streaming_content)
        next(stream)
        out = self.start(self.withdraw())
        self.finish(out)
        with self.assertNoLogs('chat.views', level='ERROR'):
            last = b''.join(stream).decode().strip().split('\n\n')[-1]
        self.assertTrue(last.startswith('event: error'))
        self.assertIn('NOT_FOUND', last)
        self.assert_all_gone(out)

"""회원 탈퇴와 채팅 요청이 겹칠 때 (REQ-USR-004, REQ-CHT-008). 실제 MySQL 행 잠금과 실제 API 경로로 확인한다.

두 요청을 서로 다른 DB 연결(스레드)에서 돌리고, 정해 둔 SQL 앞뒤에서만 멈춰 순서를 맞춘다.
테스트가 잠금을 따로 잡지는 않는다. 그래서 교착이 나면 서비스 코드의 잠금 순서 때문이다.
상대가 정말 잠금을 기다리는지는 시간이 아니라 MySQL의 연결 목록으로 확인한다 (wait_blocked).
"""
import json
import re
import threading
import time
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import DatabaseError, connection
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from accounts.models import UserProfile
from agent.models import DailyBrief, DailyTodo, MyFarm
from chat.models import ChatMessage, ChatSession
from chat.tests import ANSWER, EVIDENCE, URL, agent, search, sse
from codes.models import Item
from rag.llm import LlmError
from rag.store import StoreUnavailable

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
    """이름 붙은 SQL 앞(before)이나 뒤(after)에서 reached를 켜고 go를 기다린다."""

    def __init__(self, sql, when='before'):
        self.sql, self.when = sql, when
        self.reached, self.go = threading.Event(), threading.Event()

    def hit(self):
        if not self.reached.is_set():
            self.reached.set()
            if not self.go.wait(WAIT):
                raise AssertionError(f'{self.sql} {self.when}에서 신호를 받지 못했다')


class WithdrawBase(TransactionTestCase):
    def setUp(self):
        if connection.vendor != 'mysql':
            self.skipTest('MySQL 행 잠금이 필요하다')
        cache.clear()
        self.user = User.objects.create_user('farmer', password=PASSWORD)
        UserProfile.objects.create(user=self.user, sido='충남', sigungu='천안시')

    def start(self, job, *steps):
        """job을 새 연결에서 돌린다. out: result(응답 상태나 SSE 결과), error(예외), db_errors(DB 오류 번호), sql(실행 순서),
        running(지금 서버에 보낸 SQL), conn(MySQL 연결 번호)"""
        out = {'sql': [], 'db_errors': [], 'running': None}

        def wrapper(execute, sql, params, many, context):
            name = kind(sql)
            for s in steps:
                if s.sql == name and s.when == 'before':
                    s.hit()
            out['sql'].append(name)
            out['running'] = name
            try:
                result = execute(sql, params, many, context)
            except DatabaseError as exc:
                out['db_errors'].append(exc.args[0])
                raise
            finally:
                out['running'] = None
            for s in steps:
                if s.sql == name and s.when == 'after':
                    s.hit()
            return result

        def run():
            try:
                connection.ensure_connection()
                out['conn'] = connection.connection.thread_id()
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
            self.assertEqual((o['db_errors'], o.get('error')), ([], None))

    def wait_blocked(self, out):
        """out의 SQL이 MySQL 안에서 끝나지 않고 기다리는 것을 확인하고 그 이름을 준다.
        상대는 멈춰 있으므로 여기서 SQL이 끝나지 않는 이유는 상대가 쥔 잠금뿐이다. WAIT는 무한 대기를 막는 한도다."""
        end, seen = time.monotonic() + WAIT, None
        while time.monotonic() < end:
            now = (out['running'], len(out['sql']))
            with connection.cursor() as cur:
                cur.execute('SHOW PROCESSLIST')   # 권한이 없어도 같은 계정의 연결은 보인다
                querying = any(row[0] == out.get('conn') and row[4] == 'Query' for row in cur.fetchall())
            if now[0] and querying and now == seen:   # 같은 SQL이 이어서 두 번 보였다
                return now[0]
            seen = now if querying else None
            if not out['thread'].is_alive():
                break
            time.sleep(0.05)
        self.fail(f"잠금을 기다리지 않았다: {out['sql'][-1:]}")

    def client_(self):
        c = APIClient(raise_request_exception=False)
        c.force_login(self.user)
        return c

    def withdraw(self):
        c = self.client_()
        return lambda: c.delete('/api/users/me', {'password': PASSWORD}, format='json').status_code

    def left(self):
        mine = ChatSession.objects.filter(user_id=self.user.pk)
        return (User.objects.filter(pk=self.user.pk).count(), mine.count(),
                ChatMessage.objects.filter(session__in=mine).count())

    def cross(self, job, job_step):
        """job이 job_step에서 멈춘 사이 탈퇴를 시작하고, 탈퇴가 잠금을 기다리는 것을 확인한 뒤 job을 풀어 준다.
        반환: job, 탈퇴, 탈퇴가 기다린 SQL"""
        leave = self.withdraw()
        a = self.start(job, job_step)
        self.assertTrue(job_step.reached.wait(WAIT))
        b = self.start(leave)
        blocked = self.wait_blocked(b)
        job_step.go.set()
        self.finish(a, b)
        return a, b, blocked

    def assert_all_gone(self, withdrawn):
        self.assertEqual(withdrawn['result'], 204)
        self.assertEqual(self.left(), (0, 0, 0))


class WithdrawConcurrencyTests(WithdrawBase):
    def setUp(self):
        super().setUp()
        self.session = ChatSession.objects.create(user=self.user, title='사과')
        ChatMessage.objects.create(session=self.session, role='user', content='앞 질문')
        ChatMessage.objects.create(session=self.session, role='assistant', content='앞 답변')
        for target, kw in (('rag.retrieve.search', {'return_value': EVIDENCE}),
                           ('rag.llm.stream_tools', {'side_effect': agent([search()], ANSWER)})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def ask(self, new=False):
        c = self.client_()
        body = {'message': '질문'} if new else {'message': '질문', 'session_id': self.session.id}

        def job():
            res = c.post(URL, body, format='json')
            if res.status_code != 200:
                return res.status_code
            name, data = sse(res)[-1]
            return data['code'] if name == 'error' else name
        return job

    def erase(self):
        c = self.client_()
        return lambda: c.delete(f'/api/chat/sessions/{self.session.id}').status_code

    def answer(self):
        s = self.session
        return lambda: s.add_answer(content='답', sources=[]) is not None

    # ── 채팅 요청이 먼저 잠금: 탈퇴가 기다렸다가 그사이 저장한 것까지 지운다 ──
    # 고치기 전에는 여기 네 경우에서 교착(1213)으로 채팅 요청이 500이거나, FK 오류(1451)로 탈퇴가 500이고 데이터가 남았다
    def test_question_holds_member_then_withdraw(self):
        a, b, blocked = self.cross(self.ask(), Step('LOCK chat_session'))
        self.assertEqual(blocked, 'LOCK auth_user')
        self.assertIn(a['result'], ('done', 'NOT_FOUND'))   # 질문은 저장된다. 답변 저장 전에 탈퇴가 끝나면 NOT_FOUND
        self.assert_all_gone(b)

    def test_new_question_holds_member_then_withdraw(self):
        a, b, blocked = self.cross(self.ask(new=True), Step('INSERT INTO chat_session'))
        self.assertEqual(blocked, 'LOCK auth_user')
        self.assertIn(a['result'], ('done', 'NOT_FOUND'))
        self.assert_all_gone(b)

    def test_erase_holds_session_then_withdraw(self):
        a, b, blocked = self.cross(self.erase(), Step('UPDATE chat_message'))
        self.assertEqual(blocked, 'LOCK chat_session')
        self.assertEqual(a['result'], 204)
        self.assert_all_gone(b)

    def test_answer_holds_session_then_withdraw(self):
        a, b, blocked = self.cross(self.answer(), Step('INSERT INTO chat_message'))
        self.assertEqual(blocked, 'LOCK chat_session')
        self.assertEqual(a['result'], True)
        self.assert_all_gone(b)

    # ── 탈퇴가 먼저: 뒤에 온 요청은 아무것도 만들지 않고 정해진 응답으로 끝난다 ──
    def withdraw_first(self, job, blocked_at):
        """탈퇴가 회원 행까지 지우고 커밋하기 직전에, 이미 로그인한 요청이 들어와 blocked_at에서 잠금을 기다린다"""
        held = Step('DELETE FROM auth_user', when='after')
        b = self.start(self.withdraw(), held)
        self.assertTrue(held.reached.wait(WAIT))
        a = self.start(job)
        blocked = self.wait_blocked(a)
        held.go.set()
        self.finish(a, b)
        self.assertEqual(blocked, blocked_at)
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


class CleanupConcurrencyTests(WithdrawBase):
    """증상 진단·할 일 설명이 실패하거나 LLM을 쓰지 않아 임시 대화를 지울 때(한도를 돌려준다)와 탈퇴가 겹치는 경우.
    실제 API로 부르고 검색·LLM만 가짜로 실패시킨다."""
    # 이름: (검색 결과, LLM 결과, 응답)
    CASES = {
        '검색 저장소 장애': (StoreUnavailable('x'), None, 503),
        'LLM 오류': (None, LlmError('unavailable', 'x'), 502),
        '자료 없음': ([], None, 200),
        '예상하지 못한 오류': (RuntimeError('x'), None, 500),
    }
    PRUNING = [{**EVIDENCE[0], 'title': '사과 전정 방법', 'text': '도장지를 먼저 자르고 주지 끝을 세운다.'}]

    def setUp(self):
        super().setUp()
        self.apple = Item.objects.create(at_code='0601', name='사과', category='과실류')
        self.other = User.objects.create_user('other', password=PASSWORD)
        s = ChatSession.objects.create(user=self.other, title='남의 대화')
        ChatMessage.objects.create(session=s, role='user', content='남의 질문')

    def diagnose(self):
        c = self.client_()
        return lambda: c.post('/api/farming/diagnose', {'item_id': self.apple.item_id, 'symptom': '열매 반점'}, format='json').status_code

    def explain(self):
        farm = MyFarm.objects.create(user=self.user, item=self.apple, stage='GROWING')
        brief = DailyBrief.objects.create(farm=farm, brief_date='2026-12-22', status='OK', summary='요약', trigger='DAILY')
        todo = DailyTodo.objects.create(brief=brief, position=1, title='전정을 시작하세요', reason='전정 시기입니다.', sources=[])
        c = self.client_()
        return lambda: c.post(f'/api/todos/{todo.id}/explain').status_code

    def each_case(self, make_job, run):
        for name, (found, answer, status) in self.CASES.items():
            with self.subTest(name):
                User.objects.filter(pk=self.user.pk).delete()
                self.user = User.objects.create_user('farmer', password=PASSWORD)
                self.searching = Step('검색')   # 임시 대화를 저장(커밋)한 뒤, 지우기 전

                def search_(*args, **kwargs):
                    self.searching.hit()
                    if isinstance(found, Exception):
                        raise found
                    return self.PRUNING if found is None else found
                with mock.patch('rag.retrieve.search', side_effect=search_), mock.patch('rag.llm.complete_json', side_effect=answer) as llm:
                    a, b = run(make_job())
                self.assertEqual(llm.called, answer is not None)
                self.assertEqual(a['result'], status)
                self.assert_all_gone(b)
                self.assertEqual(ChatMessage.objects.filter(session__user=self.other).count(), 1)   # 다른 회원 것은 그대로

    def cleanup_first(self, job):
        """임시 대화의 질문까지 지우고 대화를 지우기 전에 탈퇴가 들어온다"""
        self.searching.go.set()
        a, b, blocked = self.cross(job, Step('DELETE FROM chat_message', when='after'))
        self.assertEqual(blocked, 'LOCK auth_user')
        return a, b

    def withdraw_first(self, job):
        """임시 대화를 지우기 전에 탈퇴가 회원과 대화를 잠근다"""
        held = Step('LOCK chat_session', when='after')
        leave = self.withdraw()
        a = self.start(job)
        self.assertTrue(self.searching.reached.wait(WAIT))
        b = self.start(leave, held)
        self.assertTrue(held.reached.wait(WAIT))
        self.searching.go.set()
        blocked = self.wait_blocked(a)
        held.go.set()
        self.finish(a, b)
        self.assertEqual(blocked, 'LOCK auth_user')
        return a, b

    def test_diagnose_cleanup_then_withdraw(self):
        self.each_case(self.diagnose, self.cleanup_first)

    def test_withdraw_then_diagnose_cleanup(self):
        self.each_case(self.diagnose, self.withdraw_first)

    def test_explain_cleanup_then_withdraw(self):
        self.each_case(self.explain, self.cleanup_first)

    def test_withdraw_then_explain_cleanup(self):
        self.each_case(self.explain, self.withdraw_first)

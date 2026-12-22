import threading
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import get_hasher
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import OperationalError, connection
from django.test import Client, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from . import email_verify
from .member_views import mask_email
from .models import UserProfile
from .recovery import make_reset_params

User = get_user_model()
URL = '/api/ops/members'
PW = 'pw12345678'


def make_member(username, **extra):
    user = User.objects.create_user(username, password=PW, **extra)
    UserProfile.objects.create(user=user, sido='충남', sigungu='천안시')
    return user


def patch_active(client, user, is_active, **extra):
    return client.patch(f'{URL}/{user.pk}', {'is_active': is_active}, content_type='application/json', **extra)


def outcome(res):
    return res.status_code, res.json()['error']['code'] if res.status_code >= 400 else None


class MemberAdminTest(TestCase):
    """회원 목록과 이용 정지 (REQ-OPS-003·004)."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = cls.member('admin1', is_staff=True)
        cls.old = cls.member('farmer01', email='farmer@example.com')
        User.objects.filter(pk=cls.old.pk).update(date_joined=timezone.now() - timedelta(days=30))
        cls.new = cls.member('apple77')
        cls.root = User.objects.create_superuser('root01', password=PW)   # 프로필 없음

    member = staticmethod(make_member)

    def setUp(self):
        cache.clear()   # 로그인 실패 횟수
        self.client.force_login(self.admin)

    def get(self, **params):
        res = self.client.get(URL, params)
        self.assertEqual(res.status_code, 200)
        return res.json()

    def patch(self, user, is_active, client=None):
        return patch_active(client or self.client, user, is_active)

    def login(self, client, username, password=PW):
        return client.post('/api/auth/login', {'username': username, 'password': password}, content_type='application/json')

    def test_only_staff(self):
        for user, status in [(None, 401), (self.old, 403)]:
            client = self.client_class()
            if user:
                client.force_login(user)
            self.assertEqual(client.get(URL).status_code, status)
            self.assertEqual(self.patch(self.new, False, client).status_code, status)
        self.new.refresh_from_db()
        self.assertTrue(self.new.is_active)

    def test_list_and_summary(self):
        User.objects.filter(pk=self.new.pk).update(is_active=False)
        body = self.get()
        self.assertEqual([m['username'] for m in body['data']], ['root01', 'apple77', 'admin1', 'farmer01'])
        self.assertEqual(body['meta']['summary'], {'total': 4, 'new': 3, 'suspended': 1})
        root, apple, admin, farmer = body['data']
        self.assertEqual((root['sido'], root['is_admin'], admin['is_admin'], farmer['is_admin']), (None, True, True, False))
        self.assertFalse(apple['is_active'])
        self.assertEqual((farmer['email'], farmer['sigungu'], farmer['last_login']), ('fa***@example.com', '천안시', None))
        self.assertNotIn('farmer@example.com', str(body))
        self.assertNotIn('password', farmer)

    def test_search_filter_and_page(self):
        User.objects.filter(pk=self.new.pk).update(is_active=False)
        self.assertEqual([m['username'] for m in self.get(q=' FARM ')['data']], ['farmer01'])
        self.assertEqual([m['username'] for m in self.get(status='suspended')['data']], ['apple77'])
        self.assertEqual(self.get(status='active')['meta']['total'], 3)
        second = self.get(page=2, size=3)
        self.assertEqual(([m['username'] for m in second['data']], second['meta']['total']), (['farmer01'], 4))
        self.assertEqual(self.get(page=99)['data'], [])
        self.assertEqual(self.get(q='없음')['meta']['summary']['total'], 4)   # 요약은 검색과 관계없다
        for bad in [{'page': 0}, {'size': 101}, {'status': 'x'}]:
            self.assertEqual(self.client.get(URL, bad).status_code, 400)

    def test_query_count_does_not_grow(self):
        def count():
            with CaptureQueriesContext(connection) as c:
                self.get()
            return len(c)
        before = count()
        for i in range(5):
            self.member(f'more{i}')
        self.assertEqual(count(), before)

    def test_suspend_blocks_session_and_login_then_restore(self):
        phone = self.client_class()
        self.assertEqual(self.login(phone, 'farmer01').status_code, 200)
        res = self.patch(self.old, False)
        self.assertEqual((res.status_code, res.json()['data']['is_active']), (200, False))
        self.assertEqual(phone.get('/api/users/me').status_code, 401)   # 로그인해 있어도 바로 막힌다

        res = self.login(phone, 'farmer01')
        self.assertEqual((res.status_code, res.json()['error']['code']), (403, 'ACCOUNT_SUSPENDED'))
        # 비밀번호를 모르는 사람에게는 정지된 아이디인지 알려 주지 않는다
        res = self.login(phone, 'farmer01', 'wrong-pw')
        self.assertEqual((res.status_code, res.json()['error']['code']), (401, 'INVALID_CREDENTIALS'))

        self.assertEqual(self.patch(self.old, True).json()['data']['is_active'], True)
        self.assertEqual(self.login(phone, 'farmer01').status_code, 200)

    def test_changes_only_is_active(self):
        before = User.objects.filter(pk=self.old.pk).values().get()
        self.patch(self.old, False)
        self.assertEqual(User.objects.filter(pk=self.old.pk).values().get(), {**before, 'is_active': False})

    def test_cannot_change_admins(self):
        other = self.member('admin2', is_staff=True)
        for user in (self.admin, other, self.root):
            for value in (False, True):
                res = self.patch(user, value)
                self.assertEqual((res.status_code, res.json()['error']['code']), (409, 'ADMIN_MEMBER'))
            user.refresh_from_db()
            self.assertTrue(user.is_active)

    def test_bad_requests(self):
        for value in ('false', 0, None):
            self.assertEqual(self.patch(self.old, value).status_code, 400)
        self.assertEqual(self.client.patch(f'{URL}/{self.old.pk}', [], content_type='application/json').status_code, 400)
        self.assertEqual(self.client.patch(f'{URL}/999999', {'is_active': False}, content_type='application/json').status_code, 404)
        self.old.refresh_from_db()
        self.assertTrue(self.old.is_active)

    def test_mask_email(self):
        for email, masked in [('farmer@example.com', 'fa***@example.com'), ('abc@example.com', 'ab***@example.com'),
                              ('ab@example.com', 'a***@example.com'), ('a@example.com', '***@example.com'),
                              ('', ''), ('invalid', ''), ('@example.com', ''), ('farmer@', ''),
                              ('x@farmer@example.com', '')]:
            with self.subTest(email=email):
                self.assertEqual(mask_email(email), masked)

    def test_responses_never_contain_full_email(self):
        for email in ('farmer@example.com', 'a@example.com', 'x@farmer@example.com', 'invalid-mail'):
            User.objects.filter(pk=self.old.pk).update(email=email)
            for res in (self.client.get(URL), self.patch(self.old, True)):
                self.assertEqual(res.status_code, 200)
                self.assertNotIn(email, res.content.decode())

    def test_search_treats_wildcards_as_plain_text(self):
        self.member('odd%name')
        for q, found in [('%', ['odd%name']), ('_', []), ('\\', []), ("'", [])]:
            with self.subTest(q=q):
                self.assertEqual([m['username'] for m in self.get(q=q)['data']], found)

    def test_page_edges(self):
        for bad in [{'page': '-1'}, {'page': 'a'}, {'page': '²'}, {'page': '9' * 30}, {'size': 0}, {'size': ''}]:
            with self.subTest(bad=bad):
                self.assertEqual(outcome(self.client.get(URL, bad)), (400, 'INVALID_PARAMETER'))
        self.assertEqual(self.get(page=999999999, size=100)['data'], [])
        empty = self.get(q='nobody')
        self.assertEqual((empty['data'], empty['meta']['total']), ([], 0))

    def test_same_join_time_keeps_order_across_pages(self):
        for i in range(5):
            self.member(f'same{i}')
        User.objects.update(date_joined=timezone.now())
        names = [m['username'] for p in (1, 2, 3) for m in self.get(page=p, size=3)['data']]
        self.assertEqual(names, list(User.objects.order_by('-id').values_list('username', flat=True)))

    def test_superuser_without_staff_cannot_be_changed(self):
        User.objects.filter(pk=self.root.pk).update(is_staff=False)
        self.assertEqual(outcome(self.patch(self.root, False)), (409, 'ADMIN_MEMBER'))
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active)

    def test_patch_needs_csrf_token(self):
        # 기본 테스트 클라이언트는 CSRF 검사를 건너뛰므로 켠 클라이언트로 확인한다
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(outcome(patch_active(client, self.old, False)), (403, 'CSRF_FAILED'))
        self.old.refresh_from_db()
        self.assertTrue(self.old.is_active)
        client.get('/api/auth/csrf')
        res = patch_active(client, self.old, False, headers={'X-CSRFToken': client.cookies['csrftoken'].value})
        self.assertEqual(res.status_code, 200)
        self.old.refresh_from_db()
        self.assertFalse(self.old.is_active)


class SuspendedMemberTest(TestCase):
    """정지된 회원이 로그인이나 다른 길로 들어올 수 없다 (REQ-OPS-004)."""

    def setUp(self):
        cache.clear()
        self.active = make_member('active01')
        self.user = make_member('banned01', email='banned@example.com')
        self.phone = Client()
        self.phone.force_login(self.user)   # 정지되기 전에 로그인해 둔 휴대폰
        self.reset_params = make_reset_params(self.user)   # 정지되기 전에 받은 재설정 링크
        self.set_active(False)

    def set_active(self, value):
        User.objects.filter(pk=self.user.pk).update(is_active=value)

    def post(self, url, **data):
        return self.client.post(url, data, content_type='application/json')

    def login(self, username, password=PW):
        return self.post('/api/auth/login', username=username, password=password)

    def test_login_result_and_same_hashing_work(self):
        # 해싱이 로그인 시간의 대부분이다. 계정 상태에 따라 횟수가 다르면 응답 시간으로 정지 여부가 드러난다
        hasher = type(get_hasher())
        for username, password, expected in [
            ('active01', PW, (200, None)),
            ('active01', 'wrong-pw1', (401, 'INVALID_CREDENTIALS')),
            ('nobody01', 'wrong-pw1', (401, 'INVALID_CREDENTIALS')),
            ('banned01', 'wrong-pw1', (401, 'INVALID_CREDENTIALS')),
            ('banned01', PW, (403, 'ACCOUNT_SUSPENDED')),
        ]:
            with self.subTest(username=username, expected=expected), \
                    mock.patch.object(hasher, 'encode', autospec=True, side_effect=hasher.encode) as encode:
                self.client.logout()
                res = self.login(username, password)
                self.assertEqual(outcome(res), expected)
                self.assertEqual(encode.call_count, 1)
                self.assertEqual('_auth_user_id' in self.client.session, expected[0] == 200)

    def test_wrong_password_body_is_identical(self):
        bodies = {self.login(name, 'wrong-pw1').content for name in ('active01', 'nobody01', 'banned01')}
        self.assertEqual(len(bodies), 1)

    def test_failures_lock_suspended_member_too(self):
        for _ in range(5):
            self.assertEqual(self.login('banned01', 'wrong-pw1').status_code, 401)
        self.assertEqual(outcome(self.login('banned01')), (429, 'TOO_MANY_LOGIN_ATTEMPTS'))

    def test_old_session_cannot_chat(self):
        with mock.patch('rag.llm.stream_tools') as llm:
            res = self.phone.post('/api/chat/messages', {'message': '안녕'}, content_type='application/json')
        self.assertEqual(res.status_code, 401)
        llm.assert_not_called()

    def test_old_session_works_again_after_restore(self):
        # 정지는 세션을 지우지 않는다. 풀면 다시 로그인하지 않아도 된다
        self.assertEqual(self.phone.get('/api/users/me').status_code, 401)
        self.set_active(True)
        self.assertEqual(self.phone.get('/api/users/me').status_code, 200)

    def test_recovery_does_not_help(self):
        before = User.objects.get(pk=self.user.pk).password
        for url in ('/api/auth/find-username', '/api/auth/password-reset'):
            self.assertEqual(self.post(url, email='banned@example.com').status_code, 204)   # 없는 이메일과 같은 답
        self.assertEqual(mail.outbox, [])
        res = self.post('/api/auth/password-reset/confirm', **self.reset_params,
                        new_password='newpass123', new_password_confirm='newpass123')
        self.assertEqual(outcome(res), (400, 'INVALID_RESET_TOKEN'))
        self.assertEqual(User.objects.get(pk=self.user.pk).password, before)

    def test_cannot_sign_up_again_with_same_id_or_email(self):
        def signup(username, email):
            cache.set(email_verify._key('verified', email), True, 600)
            return self.post('/api/auth/signup', username=username, email=email, password='apple2026',
                             password_confirm='apple2026', sido='충청북도', sigungu='충주시',
                             agree_terms=True, agree_privacy=True)
        self.assertEqual(outcome(signup('banned01', 'new@example.com')), (409, 'DUPLICATE_USERNAME'))
        res = signup('another01', 'BANNED@example.com')
        self.assertEqual(outcome(res), (400, 'VALIDATION_ERROR'))
        self.assertIn('email', res.json()['error']['details'])
        self.assertEqual(User.objects.count(), 2)


class SuspendRaceTest(TransactionTestCase):
    """이용 정지가 관리자 지정·탈퇴와 겹쳐도 '정지된 관리자'나 500이 생기지 않는다."""

    WAIT = 30   # 교착·멈춤을 끊는 시간일 뿐, 정상일 때는 기다리지 않는다

    def setUp(self):
        if connection.vendor != 'mysql':
            self.skipTest('MySQL 행 잠금이 필요하다')
        cache.clear()
        self.user = make_member('farmer01')
        self.admin_client, self.user_client = Client(), Client()
        self.admin_client.force_login(make_member('admin1', is_staff=True))
        self.user_client.force_login(self.user)

    def is_locked(self):
        """다른 연결이 회원 행을 잠그고 있는가. 기다리지 않고 바로 답한다."""
        probe = connection.copy()
        try:
            with probe.cursor() as cursor:
                cursor.execute('SELECT id FROM auth_user WHERE id = %s FOR UPDATE NOWAIT', [self.user.pk])
            return False
        except OperationalError as exc:
            if exc.args[0] != 3572:   # 3572 = NOWAIT인데 이미 잠겨 있음
                raise
            return True
        finally:
            probe.close()

    def suspend(self):
        return outcome(patch_active(self.admin_client, self.user, False))

    def grant(self):
        try:
            call_command('make_admin', 'farmer01', stdout=StringIO())
        except CommandError as e:
            return str(e)

    def withdraw(self):
        return self.user_client.delete('/api/users/me', {'password': PW}, content_type='application/json').status_code

    def race(self, first, sql_part, second):
        """first가 확인을 마치고 sql_part(저장)를 보내기 직전에 멈추고, 다른 DB 연결에서 second를 시작한다.

        first를 다시 움직이기 전에 두 가지를 확인한다. 시간으로 짐작하지 않으므로 느린 컴퓨터에서도 결과가 같다.
        1. second가 로그인·비밀번호 확인을 마치고, 회원 행을 잠그는 SQL을 보내기 직전까지 왔다
        2. 그때 first가 회원 행을 잠그고 있다 → second는 first가 커밋해야 지나갈 수 있다
        """
        out, problems = {}, []
        reached, finished = threading.Event(), threading.Event()   # finished: 끝났거나 잠그는 SQL에 도착함

        def arrive(execute, sql, params, many, context):
            if 'FOR UPDATE' in sql and '`auth_user`' in sql:
                reached.set()
                finished.set()
            return execute(sql, params, many, context)

        def run():
            try:
                with connection.execute_wrapper(arrive):
                    out['second'] = second()
            except Exception as exc:   # noqa: BLE001 — 스레드 안 예외를 테스트로 넘긴다
                out['error'] = exc
            finally:
                finished.set()
                connection.close()
        thread = threading.Thread(target=run, daemon=True)

        def pause(execute, sql, params, many, context):
            if sql_part in sql and not thread.ident:
                thread.start()
                finished.wait(self.WAIT)
                if not reached.is_set():
                    problems.append('second가 회원 행을 잠그려 하지 않았다')
                if not self.is_locked():
                    problems.append('first가 회원 행을 잠그지 않았다')
            return execute(sql, params, many, context)
        with connection.execute_wrapper(pause):
            out['first'] = first()
        self.assertTrue(thread.ident, f'first가 {sql_part}를 보내지 않았다')
        thread.join(self.WAIT)
        self.assertFalse(thread.is_alive(), '스레드가 끝나지 않았다 (교착)')
        if 'error' in out:
            raise out['error']
        self.assertEqual(problems, [])
        state = User.objects.filter(pk=self.user.pk).values_list('is_active', 'is_staff').first()
        return out['first'], out['second'], state

    def test_grant_first_then_suspend_is_rejected(self):
        self.assertEqual(self.race(self.grant, 'UPDATE `auth_user`', self.suspend),
                         (None, (409, 'ADMIN_MEMBER'), (True, True)))

    def test_suspend_first_then_grant_is_rejected(self):
        first, second, state = self.race(self.suspend, 'UPDATE `auth_user`', self.grant)
        self.assertEqual((first, state), ((200, None), (False, False)))
        self.assertIn('비활성 계정', second)

    def test_withdraw_first_then_suspend_is_404(self):
        self.assertEqual(self.race(self.withdraw, 'DELETE FROM `auth_user` ', self.suspend),
                         (204, (404, 'NOT_FOUND'), None))

    def test_suspend_first_then_withdraw_finishes(self):
        self.assertEqual(self.race(self.suspend, 'UPDATE `auth_user`', self.withdraw), ((200, None), 204, None))

    def test_error_in_second_is_reported(self):
        def broken():
            raise RuntimeError('두 번째 작업 실패')
        with self.assertRaisesMessage(RuntimeError, '두 번째 작업 실패'):
            self.race(self.suspend, 'UPDATE `auth_user`', broken)

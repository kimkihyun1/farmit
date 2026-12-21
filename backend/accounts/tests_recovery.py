import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from . import email_verify
from .models import UserProfile
from .tests import ME_URL, AccountTestBase

User = get_user_model()

FIND_USERNAME_URL = '/api/auth/find-username'
RESET_URL = '/api/auth/password-reset'
CONFIRM_URL = '/api/auth/password-reset/confirm'


class EmailSignupTests(AccountTestBase):
    def mark_verified(self, email):
        cache.set(email_verify._key('verified', email), True, 600)

    """이메일은 가입 필수이고, 이메일 하나에 계정 하나만 만들 수 있다."""

    def test_signup_requires_email(self):
        payload = self.signup_payload()
        del payload['email']
        res = self.client.post('/api/auth/signup', payload, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('email', res.data['error']['details'])

    def test_signup_rejects_invalid_email(self):
        res = self.signup(email='not-an-email')
        self.assertEqual(res.status_code, 400)
        self.assertIn('email', res.data['error']['details'])

    def test_signup_saves_email_lowercase(self):
        self.signup(email='Farmer01@Example.COM')
        self.assertEqual(User.objects.get(username='farmer01').email, 'farmer01@example.com')

    def test_signup_rejects_duplicate_email_ignoring_case(self):
        self.signup()
        self.client.post('/api/auth/logout')
        res = self.signup(username='farmer02', email='FARMER01@example.com')
        self.assertEqual(res.status_code, 400)
        self.assertIn('email', res.data['error']['details'])
        self.assertFalse(User.objects.filter(username='farmer02').exists())

    def test_me_returns_email(self):
        self.signup()
        self.assertEqual(self.client.get(ME_URL).data['data']['email'], 'farmer01@example.com')

    def test_old_member_without_email_can_register_one(self):
        self.signup()
        User.objects.filter(username='farmer01').update(email='')
        self.mark_verified('new@example.com')
        res = self.client.patch(ME_URL, {'email': 'new@example.com'}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['data']['email'], 'new@example.com')

    def test_update_rejects_email_used_by_other_member(self):
        self.signup()
        self.client.post('/api/auth/logout')
        self.signup(username='farmer02', email='other@example.com')
        self.mark_verified('farmer01@example.com')
        res = self.client.patch(ME_URL, {'email': 'farmer01@example.com'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('email', res.data['error']['details'])

    def test_update_allows_keeping_own_email(self):
        self.signup()
        res = self.client.patch(ME_URL, {'email': 'FARMER01@example.com'}, format='json')
        self.assertEqual(res.status_code, 200)


class RecoveryTestBase(AccountTestBase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user('farmer01', email='farmer01@example.com', password='apple2026')
        UserProfile.objects.create(user=self.user, sido='충청북도', sigungu='충주시')  # 로그인 응답이 프로필을 읽는다

    def token_params(self):
        """메일 본문 링크에서 uid와 token을 꺼낸다."""
        body = mail.outbox[-1].body
        match = re.search(r'uid=([^&\s]+)&token=([^\s]+)', body)
        self.assertIsNotNone(match, body)
        return {'uid': match.group(1), 'token': match.group(2)}

    def confirm(self, params, password='newpass123', confirm=None):
        return self.client.post(CONFIRM_URL, {
            **params, 'new_password': password, 'new_password_confirm': confirm or password}, format='json')


class FindUsernameTests(RecoveryTestBase):
    def test_sends_username_to_registered_email(self):
        res = self.client.post(FIND_USERNAME_URL, {'email': 'Farmer01@example.com'}, format='json')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['farmer01@example.com'])
        self.assertIn('farmer01', mail.outbox[0].body)

    def test_response_is_same_for_unknown_email_and_sends_nothing(self):
        res = self.client.post(FIND_USERNAME_URL, {'email': 'nobody@example.com'}, format='json')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(len(mail.outbox), 0)

    def test_rejects_malformed_email(self):
        for body in ({}, {'email': ''}, {'email': 'abc'}):
            self.assertEqual(self.client.post(FIND_USERNAME_URL, body, format='json').status_code, 400)

    def test_inactive_user_gets_no_mail(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.client.post(FIND_USERNAME_URL, {'email': 'farmer01@example.com'}, format='json')
        self.assertEqual(len(mail.outbox), 0)

    def test_same_email_is_limited_per_hour(self):
        for _ in range(5):
            self.client.post(FIND_USERNAME_URL, {'email': 'farmer01@example.com'}, format='json')
        self.assertEqual(len(mail.outbox), 3)


class PasswordResetTests(RecoveryTestBase):
    def request_reset(self, email='farmer01@example.com'):
        return self.client.post(RESET_URL, {'email': email}, format='json')

    def test_request_sends_link_to_registered_email(self):
        self.assertEqual(self.request_reset().status_code, 204)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('/password-reset/confirm?uid=', mail.outbox[0].body)

    def test_unknown_email_gets_same_response_without_mail(self):
        self.assertEqual(self.request_reset('nobody@example.com').status_code, 204)
        self.assertEqual(len(mail.outbox), 0)

    def test_confirm_changes_password(self):
        self.request_reset()
        self.assertEqual(self.confirm(self.token_params()).status_code, 204)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('newpass123'))
        self.assertEqual(self.client.post('/api/auth/login', {
            'username': 'farmer01', 'password': 'newpass123'}, format='json').status_code, 200)

    def test_link_works_only_once(self):
        self.request_reset()
        params = self.token_params()
        self.assertEqual(self.confirm(params).status_code, 204)
        res = self.confirm(params, password='another123')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data['error']['code'], 'INVALID_RESET_TOKEN')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('newpass123'))

    def test_expired_link_is_rejected(self):
        self.request_reset()
        params = self.token_params()
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            res = self.confirm(params)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data['error']['code'], 'INVALID_RESET_TOKEN')

    def test_tampered_token_or_uid_is_rejected(self):
        self.request_reset()
        params = self.token_params()
        for bad in ({**params, 'token': params['token'][:-1] + 'x'}, {**params, 'uid': 'zzzz'}):
            res = self.confirm(bad)
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.data['error']['code'], 'INVALID_RESET_TOKEN')

    def test_weak_or_mismatched_password_is_rejected(self):
        self.request_reset()
        params = self.token_params()
        self.assertIn('new_password', self.confirm(params, password='short1').data['error']['details'])
        self.assertIn('new_password', self.confirm(params, password='onlyletters').data['error']['details'])
        self.assertIn('new_password_confirm',
                      self.confirm(params, password='newpass123', confirm='different123').data['error']['details'])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('apple2026'))  # 실패하면 바뀌지 않고 링크도 그대로 쓸 수 있다
        self.assertEqual(self.confirm(params).status_code, 204)

    def test_reset_clears_login_lock(self):
        for _ in range(5):
            self.client.post('/api/auth/login', {'username': 'farmer01', 'password': 'wrong'}, format='json')
        self.request_reset()
        self.confirm(self.token_params())
        res = self.client.post('/api/auth/login', {'username': 'farmer01', 'password': 'newpass123'}, format='json')
        self.assertEqual(res.status_code, 200)


class RecoveryThrottleTests(APITestCase):
    def setUp(self):
        cache.clear()

    def test_ip_is_throttled_after_limit(self):
        with mock.patch('accounts.views.AccountRecoveryThrottle.THROTTLE_RATES', {'account_recovery': '3/hour'},
                        create=True):
            codes = [self.client.post(RESET_URL, {'email': f'a{i}@example.com'}, format='json').status_code
                     for i in range(5)]
        self.assertEqual(codes, [204, 204, 204, 429, 429])


CODE_URL = '/api/auth/email-code'
CODE_VERIFY_URL = '/api/auth/email-code/verify'


class EmailCodeTests(AccountTestBase):
    """가입과 이메일 변경은 인증번호(6자리)로 이메일을 확인한 뒤에만 된다."""

    def send_code(self, email='new@example.com'):
        return self.client.post(CODE_URL, {'email': email}, format='json')

    def sent_code(self):
        return re.search(r'\b(\d{6})\b', mail.outbox[-1].body).group(1)

    def verify(self, code, email='new@example.com'):
        return self.client.post(CODE_VERIFY_URL, {'email': email, 'code': code}, format='json')

    def test_send_code_mails_six_digits(self):
        self.assertEqual(self.send_code().status_code, 204)
        self.assertEqual(mail.outbox[0].to, ['new@example.com'])
        self.assertRegex(self.sent_code(), r'^\d{6}$')

    def test_cannot_send_to_email_already_in_use(self):
        User.objects.create_user('farmer01', email='new@example.com', password='apple2026')
        res = self.send_code()
        self.assertEqual(res.status_code, 400)
        self.assertIn('email', res.data['error']['details'])
        self.assertEqual(len(mail.outbox), 0)

    def test_rejects_malformed_email(self):
        self.assertEqual(self.send_code('abc').status_code, 400)

    def test_resend_needs_a_one_minute_wait(self):
        self.send_code()
        res = self.send_code()
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.data['error']['code'], 'EMAIL_CODE_COOLDOWN')
        self.assertEqual(len(mail.outbox), 1)

    def test_hourly_limit(self):
        for _ in range(email_verify.MAX_SENDS_PER_HOUR):
            cache.delete(email_verify._key('cooldown', 'new@example.com'))
            self.assertEqual(self.send_code().status_code, 204)
        cache.delete(email_verify._key('cooldown', 'new@example.com'))
        self.assertEqual(self.send_code().data['error']['code'], 'TOO_MANY_EMAIL_CODES')

    def test_right_code_verifies_and_signup_works_once(self):
        payload = self.signup_payload(email='new@example.com')
        cache.delete(email_verify._key('verified', 'new@example.com'))  # 테스트 도우미가 넣은 표시를 지우고 진짜 흐름으로
        self.send_code()
        self.assertEqual(self.verify(self.sent_code()).status_code, 204)
        self.assertEqual(self.client.post('/api/auth/signup', payload, format='json').status_code, 201)
        # 인증은 한 번만 쓸 수 있다
        self.client.post('/api/auth/logout')
        res = self.client.post('/api/auth/signup', {**payload, 'username': 'farmer02'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_signup_without_verification_is_rejected(self):
        payload = self.signup_payload(email='new@example.com')
        cache.delete(email_verify._key('verified', 'new@example.com'))
        res = self.client.post('/api/auth/signup', payload, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data['error']['code'], 'EMAIL_NOT_VERIFIED')
        self.assertFalse(User.objects.filter(username='farmer01').exists())

    def test_verification_does_not_carry_to_other_email(self):
        self.send_code()
        self.verify(self.sent_code())
        payload = self.signup_payload(email='other@example.com')
        cache.delete(email_verify._key('verified', 'other@example.com'))
        res = self.client.post('/api/auth/signup', payload, format='json')
        self.assertEqual(res.data['error']['code'], 'EMAIL_NOT_VERIFIED')

    def test_wrong_code_is_rejected_and_locks_after_five(self):
        self.send_code()
        real = self.sent_code()
        wrong = '000000' if real != '000000' else '111111'
        for _ in range(4):
            res = self.verify(wrong)
            self.assertEqual(res.data['error']['code'], 'INVALID_EMAIL_CODE')
        self.assertEqual(self.verify(wrong).data['error']['code'], 'EMAIL_CODE_EXPIRED')
        # 번호가 지워져서 맞는 번호도 더는 통하지 않는다
        self.assertEqual(self.verify(real).data['error']['code'], 'EMAIL_CODE_EXPIRED')

    def test_expired_code_is_rejected(self):
        self.send_code()
        code = self.sent_code()
        cache.delete(email_verify._key('code', 'new@example.com'))
        self.assertEqual(self.verify(code).data['error']['code'], 'EMAIL_CODE_EXPIRED')

    def test_code_must_be_six_digits(self):
        self.send_code()
        self.assertEqual(self.verify('12ab').status_code, 400)

    def test_new_code_invalidates_earlier_verification(self):
        self.send_code()
        self.verify(self.sent_code())
        cache.delete(email_verify._key('cooldown', 'new@example.com'))
        self.send_code()
        self.assertFalse(email_verify.is_verified('new@example.com'))

    def test_changing_email_needs_verification_but_keeping_it_does_not(self):
        self.signup()
        res = self.client.patch(ME_URL, {'email': 'changed@example.com'}, format='json')
        self.assertEqual(res.data['error']['code'], 'EMAIL_NOT_VERIFIED')
        self.assertEqual(self.client.patch(ME_URL, {'email': 'Farmer01@example.com'}, format='json').status_code, 200)
        self.send_code('changed@example.com')
        self.verify(self.sent_code(), 'changed@example.com')
        res = self.client.patch(ME_URL, {'email': 'changed@example.com'}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['data']['email'], 'changed@example.com')

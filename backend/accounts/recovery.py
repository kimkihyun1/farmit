"""비밀번호 재설정·아이디 찾기에 쓰는 메일 발송과 토큰 처리.

토큰은 Django의 PasswordResetTokenGenerator가 만든다. 서버에 따로 저장하지 않고, 비밀번호·마지막 로그인 시각이
바뀌면 저절로 무효가 되므로 한 번 쓰면 다시 쓸 수 없다. 유효 시간은 settings.PASSWORD_RESET_TIMEOUT.
"""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

logger = logging.getLogger(__name__)
User = get_user_model()


def normalize_email(value):
    return (value or '').strip().lower()


def find_user_by_email(email):
    """이메일(대소문자 무시)로 회원을 찾는다. 이메일은 회원마다 하나라 최대 한 명."""
    email = normalize_email(email)
    if not email:
        return None
    return User.objects.filter(email__iexact=email, is_active=True).first()


def email_in_use(email, exclude_user=None):
    qs = User.objects.filter(email__iexact=normalize_email(email))
    if exclude_user is not None:
        qs = qs.exclude(pk=exclude_user.pk)
    return qs.exists()


def make_reset_params(user):
    return {'uid': urlsafe_base64_encode(force_bytes(user.pk)), 'token': default_token_generator.make_token(user)}


def user_from_reset_params(uid, token):
    """uid와 token이 유효하면 회원을, 아니면 None을 돌려준다."""
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        return None
    return user if default_token_generator.check_token(user, token) else None


def _send(user, subject, body):
    # 메일 서버 오류를 응답에 드러내지 않는다 (가입된 이메일인지 알아내는 단서가 되므로). 기록만 남긴다
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email])
    except Exception:
        logger.exception('메일 발송 실패: user_id=%s', user.pk)


def send_password_reset_mail(user):
    params = make_reset_params(user)
    link = f"{settings.FRONTEND_BASE_URL}/password-reset/confirm?uid={params['uid']}&token={params['token']}"
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    _send(user, '[팜잇] 비밀번호 재설정 안내',
          f'안녕하세요, 팜잇입니다.\n\n아래 주소에서 새 비밀번호를 정해 주세요. 링크는 {minutes}분 동안만 유효하고, '
          f'한 번 쓰면 다시 쓸 수 없습니다.\n\n{link}\n\n'
          '비밀번호 재설정을 요청하지 않으셨다면 이 메일은 무시하셔도 됩니다.')


def send_username_mail(user):
    _send(user, '[팜잇] 아이디 안내',
          f'안녕하세요, 팜잇입니다.\n\n이 이메일로 가입된 아이디는 아래와 같습니다.\n\n아이디: {user.username}\n\n'
          '아이디 찾기를 요청하지 않으셨다면 이 메일은 무시하셔도 됩니다.')

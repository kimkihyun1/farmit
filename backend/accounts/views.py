from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.backends import AllowAllUsersModelBackend
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import SimpleRateThrottle

from api.responses import error, ok
from chat.models import ChatSession

from .authentication import CsrfOnlyAuthentication
from .email_verify import check_code, consume_verified, is_verified, send_code
from .recovery import (find_user_by_email, normalize_email, send_password_reset_mail, send_username_mail,
                       user_from_reset_params)
from .serializers import (EmailCodeSendSerializer, EmailCodeVerifySerializer, PasswordResetConfirmSerializer,
                          ProfileUpdateSerializer, SignupSerializer, me_data, user_data)
from .validators import is_valid_username

User = get_user_model()

# 같은 이메일로 1시간에 보낼 수 있는 아이디 찾기·비밀번호 재설정 메일 수 (남의 메일함을 채우지 못하게)
MAX_RECOVERY_MAILS_PER_EMAIL = 3
RECOVERY_WINDOW_SECONDS = 3600

# 로그인 연속 실패 5회 → 10분 잠금 (docs/api.md 2.1). 실패 횟수는 Django 캐시에 둔다.
MAX_LOGIN_FAILS = 5
LOCK_SECONDS = 600

# 아이디·비밀번호만 확인하고 정지된 회원도 돌려준다. authenticate()는 정지된 회원을 비밀번호가 틀린 것과 똑같이 None으로
# 답해서, 구분하려면 비밀번호를 한 번 더 확인해야 하고 그만큼 느려져 정지된 아이디가 드러난다.
# 비밀번호 확인에만 쓴다. settings에 등록하면 정지된 회원의 세션이 막히지 않는다.
check_credentials = AllowAllUsersModelBackend().authenticate


@api_view(['GET'])
@authentication_classes([])
@permission_classes([])
@ensure_csrf_cookie
def csrf(request):
    """CSRF 쿠키 발급. 프론트가 앱을 처음 열 때 한 번 부른다."""
    return HttpResponse(status=204)


@api_view(['GET'])
@authentication_classes([])
@permission_classes([])
def check_username(request):
    """아이디 중복 확인. 사용 중이어도 오류가 아니라 available=false로 답한다."""
    username = request.query_params.get('username', '')
    if not is_valid_username(username):
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.',
                     {'username': ['영문 소문자·숫자 4~20자로 입력해 주세요.']})
    available = not User.objects.filter(username=username).exists()
    return ok({'username': username, 'available': available})


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
def signup(request):
    """회원가입. 성공하면 바로 로그인 상태가 된다."""
    serializer = SignupSerializer(data=request.data)
    if not serializer.is_valid():
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', serializer.errors)
    if User.objects.filter(username=serializer.validated_data['username']).exists():
        return error(409, 'DUPLICATE_USERNAME', '이미 사용 중인 아이디입니다.')
    email = serializer.validated_data['email']
    if not is_verified(email):
        return error(400, 'EMAIL_NOT_VERIFIED', '이메일 인증을 완료해 주세요.', {'email': ['이메일 인증이 필요합니다.']})
    try:
        user = serializer.save()
    except IntegrityError:
        # 위 확인과 저장 사이에 같은 아이디가 먼저 들어간 경우 (DB 유일 제약이 막아 준다)
        return error(409, 'DUPLICATE_USERNAME', '이미 사용 중인 아이디입니다.')
    consume_verified(email)
    login(request, user)
    return ok(user_data(user), status=201)


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
def login_view(request):
    """로그인. 같은 아이디로 5회 연속 실패하면 10분간 잠근다."""
    if not isinstance(request.data, dict):  # 본문이 배열 등이면 .get에서 500이 나므로 먼저 거른다
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.')
    username = str(request.data.get('username', ''))
    password = str(request.data.get('password', ''))
    fail_key = f'login_fail:{username}'

    # 잠금 확인이 먼저다. 잠긴 아이디는 비밀번호가 맞아도 막는다.
    if cache.get(fail_key, 0) >= MAX_LOGIN_FAILS:
        res = error(429, 'TOO_MANY_LOGIN_ATTEMPTS', '로그인 시도가 너무 많습니다. 10분 후 다시 시도해 주세요.',
                    {'retry_after_seconds': LOCK_SECONDS})
        res['Retry-After'] = str(LOCK_SECONDS)  # docs/api.md 1.5절: 헤더도 같이 보낸다
        return res

    user = check_credentials(request, username=username, password=password)
    if user is None:
        # 없는 아이디도 똑같이 센다 (가입된 아이디를 알아내지 못하게)
        cache.set(fail_key, cache.get(fail_key, 0) + 1, LOCK_SECONDS)
        return error(401, 'INVALID_CREDENTIALS', '아이디 또는 비밀번호가 맞지 않습니다.')
    if not user.is_active:  # 비밀번호가 맞을 때만 정지됐다고 알린다 (REQ-OPS-004)
        return error(403, 'ACCOUNT_SUSPENDED', '이용이 정지된 계정입니다.')
    cache.delete(fail_key)
    login(request, user)
    return ok(me_data(user))


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
def logout_view(request):
    """로그아웃. 이미 로그아웃 상태여도 204 (결과가 같으므로 오류로 보지 않는다)."""
    logout(request)
    return HttpResponse(status=204)


@api_view(['GET', 'PATCH', 'DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def me(request):
    """내 정보 조회(GET)·수정(PATCH)·회원 탈퇴(DELETE). 로그인 필요."""
    if request.method == 'GET':
        return ok(me_data(request.user))
    if request.method == 'PATCH':
        return update_me(request)
    return delete_me(request)


def update_me(request):
    serializer = ProfileUpdateSerializer(request.user, data=request.data)
    if not serializer.is_valid():
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', serializer.errors)
    # 이메일을 바꾸거나 처음 등록할 때는 인증을 마친 이메일이어야 한다 (같은 이메일을 다시 보내는 건 괜찮다)
    email = serializer.validated_data.get('email')
    changed = email is not None and email != request.user.email.lower()
    if changed and not is_verified(email):
        return error(400, 'EMAIL_NOT_VERIFIED', '이메일 인증을 완료해 주세요.', {'email': ['이메일 인증이 필요합니다.']})
    serializer.save()
    if changed:
        consume_verified(email)
    return ok(me_data(request.user))


def delete_me(request):
    user = request.user
    password = request.data.get('password', '') if isinstance(request.data, dict) else ''
    # 실수 방지를 위해 비밀번호를 다시 확인한다
    if not user.check_password(str(password)):
        return error(401, 'INVALID_CREDENTIALS', '비밀번호가 맞지 않습니다.')
    # 프로필·관심 품목·알림은 CASCADE로 함께 삭제된다 (DB가 아니라 Django ORM이 처리하므로 ORM으로 지운다)
    with transaction.atomic():
        # 채팅 요청과 같은 순서(회원 → 대화)로 먼저 잠근다. 잠그지 않으면 ORM이 메시지 → 대화 → 회원 순으로 지워서
        # 질문·답변 저장이나 대화 삭제와 겹칠 때 교착이 나거나, 그사이 생긴 행 때문에 탈퇴가 실패한다
        User.objects.select_for_update().filter(pk=user.pk).first()
        list(ChatSession.objects.select_for_update().filter(user=user).order_by('pk').values_list('pk', flat=True))
        logout(request)
        user.delete()
    return HttpResponse(status=204)


class AccountRecoveryThrottle(SimpleRateThrottle):
    """아이디 찾기·비밀번호 재설정 요청은 접속 주소별로 제한한다 (settings ACCOUNT_RECOVERY_RATE, 기본 10/hour)."""
    scope = 'account_recovery'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


def _recovery_request(request, send):
    """이메일을 받아 가입된 회원이면 메일을 보낸다.

    가입 여부와 상관없이 같은 204로 답한다 (이메일이 가입됐는지 알아내지 못하게).
    같은 이메일은 1시간에 3통까지만 보낸다. 횟수는 가입 여부와 무관하게 센다.
    """
    email = normalize_email(request.data.get('email') if isinstance(request.data, dict) else '')
    if not email or '@' not in email or len(email) > 254:
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', {'email': ['이메일을 정확히 입력해 주세요.']})
    key = f'recovery_mail:{send.__name__}:{email}'
    count = cache.get(key, 0)
    if count < MAX_RECOVERY_MAILS_PER_EMAIL:
        cache.set(key, count + 1, RECOVERY_WINDOW_SECONDS)
        user = find_user_by_email(email)
        if user is not None:
            send(user)
    return HttpResponse(status=204)


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
@throttle_classes([AccountRecoveryThrottle])
def find_username(request):
    """아이디 찾기. 가입한 이메일로 아이디를 메일로 보낸다. 화면에는 아이디를 보여 주지 않는다."""
    return _recovery_request(request, send_username_mail)


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
@throttle_classes([AccountRecoveryThrottle])
def password_reset_request(request):
    """비밀번호 재설정 요청. 가입한 이메일로 30분짜리 재설정 링크를 보낸다."""
    return _recovery_request(request, send_password_reset_mail)


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
@throttle_classes([AccountRecoveryThrottle])
def password_reset_confirm(request):
    """메일 링크의 uid·token과 새 비밀번호로 비밀번호를 바꾼다. 링크는 한 번만 쓸 수 있다."""
    serializer = PasswordResetConfirmSerializer(data=request.data)
    if not serializer.is_valid():
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', serializer.errors)
    data = serializer.validated_data
    user = user_from_reset_params(data['uid'], data['token'])
    if user is None:
        return error(400, 'INVALID_RESET_TOKEN', '링크가 만료되었거나 이미 사용되었습니다. 다시 요청해 주세요.')
    user.set_password(data['new_password'])
    user.save(update_fields=['password'])
    cache.delete(f'login_fail:{user.username}')  # 로그인 잠금이 걸려 있었어도 풀어 준다
    return HttpResponse(status=204)


class EmailCodeThrottle(SimpleRateThrottle):
    """인증번호 보내기·확인은 접속 주소별로 제한한다 (settings EMAIL_CODE_RATE, 기본 30/hour)."""
    scope = 'email_code'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
@throttle_classes([EmailCodeThrottle])
def email_code_send(request):
    """이메일 인증번호 보내기 (가입, 이메일 등록·변경). 이미 다른 회원이 쓰는 이메일이면 400."""
    serializer = EmailCodeSendSerializer(data=request.data)
    if not serializer.is_valid():
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', serializer.errors)
    result = send_code(serializer.validated_data['email'])
    if result == 'cooldown':
        return error(429, 'EMAIL_CODE_COOLDOWN', '잠시 후 다시 받아 주세요. (1분에 한 번)')
    if result == 'limit':
        return error(429, 'TOO_MANY_EMAIL_CODES', '인증번호를 너무 많이 요청했습니다. 1시간 뒤에 다시 시도해 주세요.')
    return HttpResponse(status=204)


@api_view(['POST'])
@authentication_classes([CsrfOnlyAuthentication])
@permission_classes([])
@throttle_classes([EmailCodeThrottle])
def email_code_verify(request):
    """인증번호 확인. 맞으면 30분 안에 가입(또는 이메일 변경)을 마칠 수 있다."""
    serializer = EmailCodeVerifySerializer(data=request.data)
    if not serializer.is_valid():
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', serializer.errors)
    result = check_code(serializer.validated_data['email'], serializer.validated_data['code'])
    if result == 'invalid':
        return error(400, 'INVALID_EMAIL_CODE', '인증번호가 맞지 않습니다.')
    if result == 'expired':
        return error(400, 'EMAIL_CODE_EXPIRED', '인증번호가 만료되었거나 시도 횟수를 넘었습니다. 다시 받아 주세요.')
    return HttpResponse(status=204)

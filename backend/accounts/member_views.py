"""관리자용 회원 관리 API (docs/api.md 2.13, REQ-OPS-003·004, K75).

정지는 Django 기본 값 is_active로 한다. 정지된 회원은 로그인할 수 없고, 이미 로그인해 있던 세션도
다음 요청부터 비회원이 된다 (Django ModelBackend가 요청마다 is_active를 확인한다).
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAdminUser

from alerts.views import positive_int
from api.responses import error, ok
from prices.views import _kst_iso

User = get_user_model()
NEW_DAYS = 7
MAX_SIZE = 100
STATUSES = {'all': {}, 'active': {'is_active': True}, 'suspended': {'is_active': False}}


def mask_email(email):
    """fa***@gmail.com. 앞 두 글자까지만 보이고, 짧아도 한 글자는 가린다. 이메일 모양이 아니면 빈 문자열"""
    name, _, domain = email.partition('@')
    if not name or not domain or '@' in domain:
        return ''
    return f'{name[:min(2, len(name) - 1)]}***@{domain}'


def member_data(user):
    # 회원 프로필은 createsuperuser로 만든 계정에는 없다
    profile = getattr(user, 'userprofile', None)
    return {
        'id': user.id,
        'username': user.username,
        'email': mask_email(user.email),
        'sido': profile and profile.sido,
        'sigungu': profile and profile.sigungu,
        'date_joined': _kst_iso(user.date_joined),
        'last_login': _kst_iso(user.last_login),
        'is_active': user.is_active,
        'is_admin': user.is_staff or user.is_superuser,   # 정지할 수 없는 회원
    }


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAdminUser])
def members(request):
    """회원 목록 (최근 가입 순). 아이디 일부로 찾고 상태로 거른다."""
    page = positive_int(request.query_params.get('page'), 1)
    size = positive_int(request.query_params.get('size'), 20, MAX_SIZE)
    status = request.query_params.get('status', 'all')
    if page is None or size is None or status not in STATUSES:
        return error(400, 'INVALID_PARAMETER', '쿼리 값이 허용 범위를 벗어났습니다.')
    qs = User.objects.filter(username__icontains=request.query_params.get('q', '').strip(), **STATUSES[status])
    # 요약은 검색과 관계없이 전체 회원 기준
    summary = User.objects.aggregate(
        total=Count('id'),
        new=Count('id', filter=Q(date_joined__gte=timezone.now() - timedelta(days=NEW_DAYS))),
        suspended=Count('id', filter=Q(is_active=False)))
    rows = qs.select_related('userprofile').order_by('-date_joined', '-id')[(page - 1) * size:page * size]
    return ok([member_data(u) for u in rows],
              {'page': page, 'size': size, 'total': qs.count(), 'new_days': NEW_DAYS, 'summary': summary})


@api_view(['PATCH'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAdminUser])
def member_detail(request, user_id):
    """이용 정지(is_active=false)·해제(true). 관리자와 슈퍼유저는 바꾸지 않는다 (자기 자신도 관리자라 여기에 걸린다)."""
    is_active = request.data.get('is_active') if isinstance(request.data, dict) else None
    if not isinstance(is_active, bool):
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', {'is_active': ['true 또는 false로 보내 주세요.']})
    # 회원 행을 잠그고 확인 → 저장한다. 그 사이 관리자 지정(make_admin)이나 탈퇴가 끼어들지 못하고, 응답이 저장한 값과 같다
    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if user is None:
            return error(404, 'NOT_FOUND', '없는 회원입니다.')
        if user.is_staff or user.is_superuser:
            return error(409, 'ADMIN_MEMBER', '관리자 계정은 정지하거나 해제할 수 없습니다.')
        user.is_active = is_active
        user.save(update_fields=['is_active'])
        return ok(member_data(user))

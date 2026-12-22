import re
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers

from chat.limits import remaining_today
from codes.models import Item, Market
from codes.regions import sigungu_coords

from .models import UserInterestItem, UserInterestMarket, UserProfile
from .recovery import email_in_use, normalize_email
from .validators import is_valid_username

User = get_user_model()


def validate_item_ids(value):
    """관심 품목 ID 목록 검사. 가입과 내 정보 수정이 함께 쓴다.

    없는 ID가 섞여 있으면 오류, 통과하면 중복을 없앤 목록(순서 유지)을 돌려준다.
    """
    if Item.objects.filter(item_id__in=value).count() != len(set(value)):
        raise serializers.ValidationError('존재하지 않는 품목이 포함되어 있습니다.')
    return list(dict.fromkeys(value))


def validate_password_rules(value):
    """비밀번호 규칙. 가입과 비밀번호 재설정이 함께 쓴다."""
    if len(value) < 8:
        raise serializers.ValidationError('비밀번호는 8자 이상이어야 합니다.')
    if not re.search(r'[A-Za-z]', value) or not re.search(r'[0-9]', value):
        raise serializers.ValidationError('비밀번호는 영문자와 숫자를 모두 포함해야 합니다.')
    return value


def validate_unique_email(value, user=None):
    """이메일은 회원마다 하나. 대소문자는 구분하지 않고 소문자로 저장한다."""
    value = normalize_email(value)
    if email_in_use(value, exclude_user=user):
        raise serializers.ValidationError('이미 사용 중인 이메일입니다.')
    return value


class SignupSerializer(serializers.Serializer):
    username = serializers.CharField()
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    password_confirm = serializers.CharField(write_only=True, trim_whitespace=False)
    sido = serializers.CharField(max_length=20)
    sigungu = serializers.CharField(max_length=20)
    interest_item_ids = serializers.ListField(
        child=serializers.IntegerField(), max_length=5, required=False, default=list)
    agree_terms = serializers.BooleanField()
    agree_privacy = serializers.BooleanField()

    def validate_username(self, value):
        if not is_valid_username(value):
            raise serializers.ValidationError('영문 소문자·숫자 4~20자로 입력해 주세요.')
        return value

    def validate_password(self, value):
        return validate_password_rules(value)

    def validate_email(self, value):
        return validate_unique_email(value)

    def validate_interest_item_ids(self, value):
        return validate_item_ids(value)

    def validate(self, attrs):
        errors = {}
        if attrs['password'] != attrs['password_confirm']:
            errors['password_confirm'] = ['비밀번호가 일치하지 않습니다.']
        if not attrs['agree_terms']:
            errors['agree_terms'] = ['이용약관에 동의해 주세요.']
        if not attrs['agree_privacy']:
            errors['agree_privacy'] = ['개인정보 처리방침에 동의해 주세요.']
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        # 세 테이블 중 하나라도 실패하면 전부 되돌린다 (ACID의 원자성)
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password'],
        )
        # 좌표는 시군구 중심 (판매 추천의 시장까지 거리 계산용). 목록에 없는 곳이면 비워 둔다
        lat, lng = sigungu_coords(validated_data['sido'], validated_data['sigungu'])
        UserProfile.objects.create(
            user=user,
            sido=validated_data['sido'],
            sigungu=validated_data['sigungu'],
            lat=lat,
            lng=lng,
        )
        UserInterestItem.objects.bulk_create(
            [UserInterestItem(user=user, item_id=item_id) for item_id in validated_data['interest_item_ids']]
        )
        return user


class ProfileUpdateSerializer(serializers.Serializer):
    """내 정보 수정(PATCH). 보낸 필드만 바꾼다. 아이디는 바꿀 수 없다."""

    email = serializers.EmailField(max_length=254, required=False)
    sido = serializers.CharField(max_length=20, required=False)
    sigungu = serializers.CharField(max_length=20, required=False)
    interest_item_ids = serializers.ListField(
        child=serializers.IntegerField(), max_length=5, required=False)
    interest_market_ids = serializers.ListField(
        child=serializers.CharField(max_length=6), max_length=5, required=False)
    transport_cost_per_km = serializers.IntegerField(min_value=0, required=False)
    storage_cost_per_week = serializers.IntegerField(min_value=0, required=False)
    # 0 이상 100 미만 (%). 소수 둘째 자리까지 저장하므로 최대 99.99
    loss_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=Decimal('99.99'), required=False)

    # UserProfile에 그대로 옮겨 담는 필드 (관심 품목은 다른 테이블이라 따로 처리)
    PROFILE_FIELDS = ('sido', 'sigungu', 'transport_cost_per_km', 'storage_cost_per_week', 'loss_rate')

    def validate_email(self, value):
        return validate_unique_email(value, user=self.instance)

    def validate_interest_item_ids(self, value):
        return validate_item_ids(value)

    def validate_interest_market_ids(self, value):
        # 없는 시장이 섞여 있으면 오류, 통과하면 중복을 없앤 목록(순서 유지)
        if Market.objects.filter(market_id__in=value).count() != len(set(value)):
            raise serializers.ValidationError('존재하지 않는 시장이 포함되어 있습니다.')
        return list(dict.fromkeys(value))

    def validate(self, attrs):
        if 'username' in self.initial_data:
            raise serializers.ValidationError({'username': ['아이디는 바꿀 수 없습니다.']})
        return attrs

    @transaction.atomic
    def update(self, user, validated_data):
        if 'email' in validated_data:
            user.email = validated_data['email']
            user.save(update_fields=['email'])
        profile = user.userprofile
        for field in self.PROFILE_FIELDS:
            if field in validated_data:
                setattr(profile, field, validated_data[field])
        # 위치를 바꾸면 좌표도 그 시군구 중심으로 다시 맞춘다 (옛 위치 좌표가 남지 않게)
        if 'sido' in validated_data or 'sigungu' in validated_data:
            profile.lat, profile.lng = sigungu_coords(profile.sido, profile.sigungu)
        profile.save()

        # 관심 품목은 보낸 목록으로 통째로 교체한다 (빈 목록이면 모두 해제)
        if 'interest_item_ids' in validated_data:
            UserInterestItem.objects.filter(user=user).delete()
            UserInterestItem.objects.bulk_create(
                [UserInterestItem(user=user, item_id=item_id) for item_id in validated_data['interest_item_ids']]
            )
        # 관심 시장도 같은 방식으로 통째로 교체한다
        if 'interest_market_ids' in validated_data:
            UserInterestMarket.objects.filter(user=user).delete()
            UserInterestMarket.objects.bulk_create(
                [UserInterestMarket(user=user, market_id=market_id)
                 for market_id in validated_data['interest_market_ids']]
            )
        return user


def user_data(user):
    """가입 응답 모양 (docs/api.md 2.1)."""
    profile = user.userprofile
    items = UserInterestItem.objects.filter(user=user).select_related('item')
    return {
        'id': user.id,
        'username': user.username,
        'sido': profile.sido,
        'sigungu': profile.sigungu,
        'interest_items': [{'item_id': i.item_id, 'name': i.item.name} for i in items],
    }


def me_data(user):
    """내 정보 응답 모양. 로그인·GET/PATCH /users/me가 함께 쓴다."""
    profile = user.userprofile
    data = user_data(user)
    markets = UserInterestMarket.objects.filter(user=user).select_related('market')
    data.update({
        'email': user.email,  # 이메일이 없는 옛 회원은 ''. 내 정보에서 등록하게 안내한다
        'interest_markets': [{'market_id': m.market_id, 'name': m.market.name} for m in markets],
        'transport_cost_per_km': profile.transport_cost_per_km,
        'storage_cost_per_week': profile.storage_cost_per_week,
        'loss_rate': float(profile.loss_rate),
        'chat_remaining_today': remaining_today(user),
        'is_staff': user.is_staff,  # 관리자 메뉴를 보일지 정할 때만 쓴다. 권한은 각 API가 막는다
    })
    return data


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password_confirm = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_new_password(self, value):
        return validate_password_rules(value)

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({'new_password_confirm': ['비밀번호가 일치하지 않습니다.']})
        return attrs


class EmailCodeSendSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)

    def validate_email(self, value):
        return validate_unique_email(value)


class EmailCodeVerifySerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    code = serializers.RegexField(r'^\d{6}$', error_messages={'invalid': '인증번호 6자리를 입력해 주세요.'})

    def validate_email(self, value):
        return normalize_email(value)

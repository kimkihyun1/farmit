"""이미 가입한 회원을 관리자(is_staff)로 바꾸거나 해제한다 (REQ-OPS-002, K74).

    python manage.py make_admin farmer01            # 관리자로 지정
    python manage.py make_admin farmer01 --revoke   # 해제

createsuperuser로 만든 계정은 회원 프로필(지역)이 없어 팜잇 화면에서 로그인할 수 없다.
그래서 화면에서 먼저 가입하고 이 명령으로 바꾼다. 비밀번호는 다루지 않는다.
슈퍼유저는 바꾸지 않는다: is_staff만 빼면 Django 관리 화면(/admin)에 들어갈 수 없게 된다.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = '가입한 회원을 관리자(is_staff)로 지정하거나 해제한다'

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--revoke', action='store_true', help='관리자에서 해제한다')

    @transaction.atomic
    def handle(self, *args, username, revoke, **options):
        users = get_user_model().objects.filter(username=username)
        # 회원 행을 잠근다: 확인과 저장 사이에 이용 정지(member_views)가 끼어들면 풀 수 없는 '정지된 관리자'가 생긴다
        user = users.select_for_update().first()
        if user is None:
            raise CommandError(f'가입한 회원이 아닙니다: {username}. 팜잇 화면에서 먼저 가입해 주세요.')
        if user.is_superuser:
            raise CommandError(f'슈퍼유저는 이 명령으로 바꾸지 않습니다: {username}')
        # 해제는 막지 않는다: 비활성 계정에 남은 권한도 거둘 수 있어야 한다
        if not revoke and not user.is_active:
            raise CommandError(f'비활성 계정은 관리자로 지정할 수 없습니다: {username}')
        if not revoke and not hasattr(user, 'userprofile'):
            raise CommandError(f'회원 프로필이 없어 팜잇에 로그인할 수 없는 계정입니다: {username}. 팜잇 화면에서 가입한 계정을 써 주세요.')
        users.update(is_staff=not revoke)   # 비밀번호 등 다른 값은 건드리지 않게 is_staff만 UPDATE 한다
        self.stdout.write(f'{username}: 관리자 {"해제" if revoke else "지정"} 완료')

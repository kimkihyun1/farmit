"""내 농사 전체의 오늘 할 일 만들기 (K66, REQ-AGT-003)

사용: python manage.py make_briefs [--after 07:30] [--force]
- compose의 brief-maker 서비스가 10분마다 부른다. 필요한 것만 만들므로 여러 번 돌려도 된다 (agent/brief.py needs_refresh)
- --after: 한국 시간으로 이 시각 전이면 아무것도 하지 않는다. 가격 수집(collect_daily, 한국 07:00)이 끝난 뒤에 만들려는 것
- --force: 오늘 것이 있어도 모두 다시 만든다 (체크한 할 일은 그대로 둔다)
- 실제로 만든 것이 있을 때만 collect_log(source=brief)에 한 줄 남긴다. api_calls = 만든 묶음들의 도구 호출 수
"""
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum
from django.utils import timezone

from agent import brief
from agent.models import DailyBrief
from api.models import CollectLog

KST = ZoneInfo('Asia/Seoul')


class Command(BaseCommand):
    help = '모든 내 농사의 오늘 할 일을 필요한 것만 만든다'

    def add_arguments(self, parser):
        parser.add_argument('--after', default='00:00', help='한국 시간 HH:MM. 이 시각 전이면 건너뛴다 (기본 00:00)')
        parser.add_argument('--force', action='store_true', help='오늘 것이 있어도 다시 만든다')

    def handle(self, *args, **opts):
        try:
            after = time.fromisoformat(opts['after'])
        except ValueError:
            raise CommandError('--after는 HH:MM 형식이어야 합니다.')
        started = timezone.now()
        now_kst = started.astimezone(KST)
        if now_kst.time() < after:
            self.stdout.write(f'{opts["after"]} 전이라 건너뜀')
            return
        today = now_kst.date()
        fresh_after = datetime.combine(today, after, KST)
        count = brief.run_daily(today, fresh_after, started, force=opts['force'])
        if not (count['made'] or count['failed']):
            self.stdout.write('만들 것이 없음')
            return
        calls = DailyBrief.objects.filter(brief_date=today, updated_at__gte=started).aggregate(n=Sum('tool_calls'))['n'] or 0
        problems = [f'{label} {count[key]}건' for key, label in (('failed', '실패'), ('fallback', 'LLM 실패로 기본 할 일'))
                    if count[key]]
        CollectLog.objects.create(
            source='brief', target_date=today, started_at=started, finished_at=timezone.now(),
            status='partial' if problems else 'success', row_count=count['made'], api_calls=calls,
            error_msg=', '.join(problems) or None)
        self.stdout.write(f"{today} 오늘 할 일 {count['made']}건 만듦" + (f" ({', '.join(problems)})" if problems else ''))

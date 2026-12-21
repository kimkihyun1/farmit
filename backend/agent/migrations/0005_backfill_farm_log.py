"""0003 전에 체크한 할 일(done_at 있음)의 농사 일지를 만든다 (Codex 리뷰 B-1).

0003은 state만 DONE으로 맞추고 FarmLog는 만들지 않아, 그 할 일이 달력·에이전트의 최근 일지에서 빠졌다.
- log_date는 done_at(UTC)의 한국 날짜다. 이미 일지가 있는 할 일은 건드리지 않는다 (여러 번 돌려도 같다)
- 모델은 모두 historical model(apps.get_model)만 쓰고, 작업 이름(task_key) 규칙은 2026-12-21 기준을 이 파일에 고정해 둔다.
  앱 코드(agent.farmlog·farming.schedule)가 나중에 바뀌어도 새 DB에서 이 마이그레이션의 결과가 같게 하려는 것 (2차 리뷰 B2-4)
- 할 일을 500건씩 읽고 쓴다
"""
import re
from zoneinfo import ZoneInfo

from django.db import migrations

KST = ZoneInfo('Asia/Seoul')
BATCH = 500
OTHER = '기타'
GROWTH_STAGE_PREFIX = '생육과정'
GROWTH_WORDS = ['발아', '전엽', '개화', '꽃눈분화', '생장비대', '성숙', '착색', '낙엽', '휴면', '생육기']
CAUTION_WORDS = ['병해충 발생', '병해충발생', '장마', '호우', '태풍']
TASK_KEYWORDS = {
    '심기': ['심기', '아주심기', '정식', '옮겨심기', '묘목심기', '파종', '씨뿌림', '씨뿌리기'],
    '파종': ['파종', '씨뿌림', '씨뿌리기'],
    '수확': ['수확'],
    '전정': ['전정', '가지치기', '정지'],
    '시비': ['거름', '시비', '비료'],
    '봉지씌우기': ['봉지'],
    '꽃솎기': ['꽃솎기', '열매솎기', '적화', '적과'],
}


def _flat(text):
    return re.sub(r'\s+', '', text)


def _is_work(task):
    """농작업인지 (생육 단계·주의 시기가 아니면 농작업). farming.schedule.task_kind의 2026-12-21 규칙"""
    parts = [p.strip() for p in task.split(',') if p.strip()] or [task]
    if any(w in p for p in parts for w in CAUTION_WORDS):
        return False
    return not all(any(w in p for w in GROWTH_WORDS) for p in parts)


def task_key(title, work_names):
    """할 일 제목 → 작업 이름. agent.farmlog.task_key의 2026-12-21 규칙"""
    flat = _flat(title)
    for name in work_names:
        for part in re.split(r'[,·/]', name):
            part = _flat(part)
            if len(part) >= 2 and part in flat:
                return part[:50]
    for key, words in TASK_KEYWORDS.items():
        if any(w in flat for w in words):
            return key
    return OTHER


def forwards(apps, schema_editor):
    DailyTodo = apps.get_model('agent', 'DailyTodo')
    FarmLog = apps.get_model('agent', 'FarmLog')
    FarmSchedule = apps.get_model('farming', 'FarmSchedule')
    names = {}   # item_id → 농작업 이름 목록 (DB 순서)

    def work_names(item_id):
        if item_id not in names:
            rows = (FarmSchedule.objects.filter(item_id=item_id, stage__startswith=GROWTH_STAGE_PREFIX)
                    .order_by('id').values_list('task_name', flat=True))
            names[item_id] = [n for n in dict.fromkeys(rows) if _is_work(n)]
        return names[item_id]

    todos = (DailyTodo.objects.filter(done_at__isnull=False, log__isnull=True)
             .select_related('brief__farm').order_by('id'))
    batch = []
    for t in todos.iterator(chunk_size=BATCH):
        farm = t.brief.farm
        batch.append(FarmLog(farm_id=farm.id, todo_id=t.id, log_date=t.done_at.astimezone(KST).date(), text=t.title[:100],
                             task_key=task_key(t.title, work_names(farm.item_id)), result='DONE', source='AUTO'))
        if len(batch) >= BATCH:
            FarmLog.objects.bulk_create(batch)
            batch = []
    FarmLog.objects.bulk_create(batch)


class Migration(migrations.Migration):

    dependencies = [
        ('agent', '0004_weekly_plan'),
        ('farming', '0002_weeklyfarminfo'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]

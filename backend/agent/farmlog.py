"""농사 일지와 할 일 이월 규칙 (2026-12-21, REQ-AGT-004·010). LLM 없음. 날짜·횟수는 모두 여기서 정한다.

- 일지: 할 일을 끝냄·건너뜀으로 바꾸면 FarmLog를 남기고, 되돌리면 지운다. 회원이 따로 쓰지 않아도 체크 한 번이 기록이 된다.
- 작업 이름(task_key): "거름을 줬는지"를 찾으려면 같은 일이 같은 이름이어야 한다.
  농작업일정의 작업 이름 → 작업 묶음(schedule.TASK_KEYWORDS: 시비·전정 등) → '기타' 순으로 맞춘다.
- 이월: 가장 최근 지난 날의 할 일 중 아직(OPEN)·내일로 미룸(POSTPONED)인 것을 오늘 할 일로 넘긴다.
  · 넘어온 일을 처음 보여 줄 때는 "어제 하셨나요?"를 묻는다 (체크 안 함 ≠ 안 함, 깜빡했을 수 있다)
  · 두 번 넘어오면 "미룰까요 / 건너뛸까요"를 묻는다
  · 세 번 넘어와도 손대지 않은 일은 더 넘기지 않는다 (회원이 미룸을 고른 일은 계속 넘긴다)
  · 주간 계획에서 나온 일(plan_item)은 권장 시기(window)로 정한다: 오늘이 window_end 이하면 넘기고, 지났으면 넘기지 않는다.
    넘기지 않은 계획 항목은 아직(PLANNED)으로 남아 다음 주 계획 맨 앞에 다시 들어간다 (plan.ensure). 미룸을 골랐어도 같다
  · 계획에서 나오지 않은 일은 제목에 날짜가 박혀 있으면("12월 7주 판매 계획", "내일 비 오기 전에 …") 그날 할 일이라 넘기지 않는다.
    회원이 미룸을 고른 일은 날짜가 있어도 넘긴다
"""
import re
from datetime import timedelta

from django.db import transaction

from farming import schedule as sch

from .models import DailyBrief, DailyTodo, FarmLog, PlanItem

LOG_DAYS = 14        # 에이전트에 보여 줄 최근 일지 기간
LOG_LINES = 20       # 일지 줄 수 상한 (질문이 길어지지 않게)
CONFIRM_AT = 2       # 이만큼 넘어온 일은 미룰지 건너뛸지 묻는다
MAX_CARRY = 3        # 이만큼 넘어와도 손대지 않은 일은 더 넘기지 않는다
OTHER = '기타'
# 그날·그 주에 묶인 할 일: "12월 7주", "12월 7일 주", "12월 20일", 오늘·내일·모레·이번 주
DATED = re.compile(r'\d{1,2}\s*월\s*\d{1,2}\s*(?:일|주)|오늘|내일|모레|이번\s*주')
RESULT_LABEL = dict(FarmLog.RESULTS)


def _flat(text):
    return re.sub(r'\s+', '', text)


def task_key(title, rows):
    """할 일 제목 → 작업 이름. rows: schedule.load_rows 결과 (그 품목의 농작업일정)."""
    flat = _flat(title)
    for r in rows:
        if r['kind'] != sch.KIND_WORK:
            continue
        for part in re.split(r'[,·/]', r['task_name']):
            part = _flat(part)
            if len(part) >= 2 and part in flat:
                return part[:50]
    for key, words in sch.TASK_KEYWORDS.items():
        if any(w in flat for w in words):
            return key
    return OTHER


def set_state(todo, state, now, today):
    """할 일 상태를 바꾸고 일지를 맞춘다. 끝냄·건너뜀이면 기록, 아직·미룸이면 자동 기록을 지운다."""
    if todo.state == state:
        return todo
    farm = todo.brief.farm
    with transaction.atomic():
        todo.state = state
        todo.done_at = now if state == 'DONE' else None
        todo.save(update_fields=['state', 'done_at'])
        if state in ('DONE', 'SKIPPED'):
            FarmLog.objects.update_or_create(todo=todo, defaults={
                'farm': farm, 'log_date': today, 'text': todo.title, 'result': state, 'source': 'AUTO',
                'task_key': task_key(todo.title, sch.load_rows(farm.item))})
        else:
            FarmLog.objects.filter(todo=todo, source='AUTO').delete()
        if todo.plan_item_id:            # 계획 항목도 함께: 끝냄·건너뜀이면 그대로, 되돌리면 할 예정으로
            PlanItem.objects.filter(pk=todo.plan_item_id).exclude(state='CARRIED').update(
                state=state if state in ('DONE', 'SKIPPED') else 'PLANNED')
    return todo


def dated(title):
    """제목에 날짜가 박혀 있으면 True (그날 할 일이라 다음 날로 넘기지 않는다)."""
    return bool(DATED.search(title))


def to_carry(farm, today):
    """오늘로 넘길 할 일 (가장 최근 지난 날의 것, 보여 준 순서). 이미 넘긴 일은 빼므로 여러 번 불러도 된다."""
    prev = DailyBrief.objects.filter(farm=farm, brief_date__lt=today).order_by('-brief_date').first()
    if prev is None:
        return []
    rows = prev.todos.filter(state__in=['OPEN', 'POSTPONED'], carried_to__isnull=True).select_related('plan_item')
    return [t for t in rows if _carry(t, today)]


def _carry(todo, today):
    """이 할 일을 오늘로 넘길지. 회원이 미룸을 골랐거나, 세 번 넘어오기 전이고 날짜에 묶이지 않은 일만 넘긴다."""
    if todo.plan_item is not None:       # 계획 항목: 날짜는 window가 정한다 (제목 정규식은 보지 않는다)
        return today <= todo.plan_item.window_end and (todo.state == 'POSTPONED' or todo.carry_count < MAX_CARRY)
    return todo.state == 'POSTPONED' or (todo.carry_count < MAX_CARRY and not dated(todo.title))


def carried_copy(todo, brief, position):
    return DailyTodo(brief=brief, position=position, title=todo.title, reason=todo.reason, sources=todo.sources,
                     carried_from=todo, carry_count=todo.carry_count + 1, plan_item=todo.plan_item)


def prompt(todo):
    """화면이 물어볼 것: None · 'ASK_DONE'(어제 하셨나요?) · 'CONFIRM'(미룰까요 / 건너뛸까요?).
    회원이 이미 미룸을 고른 일은 다시 묻지 않는다."""
    if todo.state != 'OPEN' or not todo.carry_count:
        return None
    if todo.carried_from is not None and todo.carried_from.state == 'POSTPONED':
        return None
    return 'CONFIRM' if todo.carry_count >= CONFIRM_AT else 'ASK_DONE'


def recent_lines(farm, today):
    """에이전트에 보여 줄 최근 14일 일지 (새것부터). 예: '- 12월 19일: 전정을 시작하세요 (작업: 전정, 했음)'"""
    rows = (FarmLog.objects.filter(farm=farm, log_date__gte=today - timedelta(days=LOG_DAYS), log_date__lte=today)
            .order_by('-log_date', '-id')[:LOG_LINES])
    return [f'- {r.log_date.month}월 {r.log_date.day}일: {r.text} (작업: {r.task_key}, {RESULT_LABEL[r.result]})'
            for r in rows]


def carried_titles(farm, today):
    """오늘 할 일에 넘어왔거나 넘어올 일의 제목 (에이전트가 같은 일을 또 만들지 않게)."""
    today_rows = DailyTodo.objects.filter(brief__farm=farm, brief__brief_date=today, carry_count__gt=0)
    return list(dict.fromkeys([t.title for t in today_rows] + [t.title for t in to_carry(farm, today)]))

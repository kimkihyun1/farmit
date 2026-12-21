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

LOG_DAYS = 14        # 에이전트에 보여 줄 최근 일지 기간 (오늘 포함 14일)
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
    if todo.valid_until is not None:     # 특보·판매 추천: 원본 자료의 유효 기간이 정한다 (제목의 발표일·기준 주는 보지 않는다)
        return today <= todo.valid_until and (todo.state == 'POSTPONED' or todo.carry_count < MAX_CARRY)
    return todo.state == 'POSTPONED' or (todo.carry_count < MAX_CARRY and not dated(todo.title))


def carried_copy(todo, brief, position):
    return DailyTodo(brief=brief, position=position, title=todo.title, reason=todo.reason, sources=todo.sources,
                     carried_from=todo, carry_count=todo.carry_count + 1, plan_item=todo.plan_item, ref=todo.ref,
                     valid_until=todo.valid_until)


def prompt(todo):
    """화면이 물어볼 것: None · 'ASK_DONE'(어제 하셨나요?) · 'CONFIRM'(미룰까요 / 건너뛸까요?).
    회원이 이미 미룸을 고른 일은 다시 묻지 않는다."""
    if todo.state != 'OPEN' or not todo.carry_count:
        return None
    if todo.carried_from is not None and todo.carried_from.state == 'POSTPONED':
        return None
    return 'CONFIRM' if todo.carry_count >= CONFIRM_AT else 'ASK_DONE'


def log_since(today):
    """최근 일지 기간의 첫날: 오늘 포함 LOG_DAYS일 (12/21이면 12/8~12/21)"""
    return today - timedelta(days=LOG_DAYS - 1)


def recent_lines(farm, today):
    """에이전트에 보여 줄 최근 14일 일지 (새것부터). 예: '- 12월 19일: 전정을 시작하세요 (작업: 전정, 했음)'"""
    rows = (FarmLog.objects.filter(farm=farm, log_date__gte=log_since(today), log_date__lte=today)
            .order_by('-log_date', '-id')[:LOG_LINES])
    return [f'- {r.log_date.month}월 {r.log_date.day}일: {r.text} (작업: {r.task_key}, {RESULT_LABEL[r.result]})'
            for r in rows]


def carried_titles(farm, today):
    """오늘 할 일에 넘어왔거나 넘어올 일의 제목 (에이전트가 같은 일을 또 만들지 않게)."""
    today_rows = DailyTodo.objects.filter(brief__farm=farm, brief__brief_date=today, carry_count__gt=0)
    return list(dict.fromkeys([t.title for t in today_rows] + [t.title for t in to_carry(farm, today)]))


def slot_start(d):
    """d가 든 순(상순 1~10일 · 중순 11~20일 · 하순 21일~)의 첫날. 농작업일정이 시기를 이 단위로 적는다."""
    return d.replace(day=1 if d.day <= 10 else 11 if d.day <= 20 else 21)


def drop_known(items, farm, today):
    """LLM 없이 만든 기본 할 일·계획(FALLBACK) 후보에서 다시 권하지 않을 것을 뺀다 (Codex 리뷰 B-3, 2·3차).
    같은 일인지는 표시 제목이 아니라 원본 자료(ref)로 본다. 제목은 보여 주기용이라 바뀌어도 된다.
    - 특보·판매 추천(alert:·sale:): 같은 자료로 한 번이라도 할 일을 만들었으면 새로 만들지 않는다.
      아직 안 한 일은 다음 날로 넘어가고(유효 기간 안에서, farmlog._carry), 끝냄·건너뜀·세 번 넘어와 멈춤·기간 지남은
      그대로 끝난 것이다. 새 특보·새 예측 기준 주·새 정산일은 ref가 달라 새 할 일이 된다
    - 농작업일정(schedule:): 같은 작업을 끝냈거나 건너뛰었거나 세 번 넘어와 멈춘 순과 그다음 순에는 다시 권하지 않고,
      그 뒤 순부터 다시 권한다 (일정이 순 단위라 작업별 주기를 따로 정하지 않는다). 아직 안 한 일은 넘어오므로 새로 만들지 않아도 된다.
      작업 분류(task_key)로는 묶지 않는다. ref가 없던 옛 기록은 같은 제목의 일지로 맞춘다
    후보 전체를 쿼리 두 번으로 본다 (후보마다 DB를 부르지 않는다). 오늘 새로 만든 아직인 일(다시 만들 때 지워질 것)은 세지 않는다."""
    # 유효 기간이 지난 자료로는 처음 보는 것이라도 새로 만들지 않는다. 마지막 날은 만든다 (넘기는 기준 _carry와 같다, 4차 리뷰)
    items = [i for i in items if i.get('valid_until') is None or i['valid_until'] >= today]
    refs = [i['ref'] for i in items if i.get('ref')]
    if not refs:
        return items
    repeat_since = slot_start(slot_start(today) - timedelta(days=1))   # 지난 순의 첫날
    rows = (DailyTodo.objects.filter(brief__farm=farm, ref__in=refs, brief__brief_date__lte=today)
            .exclude(brief__brief_date=today, state='OPEN', carry_count=0)
            .values_list('ref', 'brief__brief_date', 'state', 'carry_count'))
    seen, closed = set(), set()
    for ref, day, state, count in rows:
        seen.add(ref)
        if day >= repeat_since and (state in ('DONE', 'SKIPPED') or count >= MAX_CARRY):
            closed.add(ref)
    old_titles = set(FarmLog.objects.filter(farm=farm, log_date__gte=repeat_since, log_date__lte=today, todo__ref='')
                     .values_list('text', flat=True))

    def keep(i):
        ref = i.get('ref', '')
        if ref.startswith('schedule:'):
            return ref not in closed and i['title'] not in old_titles
        return ref not in seen
    return [i for i in items if keep(i)]

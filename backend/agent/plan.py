"""주간 계획 (2026-12-21, REQ-AGT-011). 내 농사 1건의 한 주 할 일을 주 1회 에이전트로 만든다.

흐름: 그 주 첫 오늘 할 일을 만들 때 ensure() → 지난주 못 끝낸 항목 정리 → 도구 호출 에이전트 → 근거·날짜 검증 → 저장
- 큰 판단은 주 1회만 한다. 매일 할 일은 이 계획에서 오늘이 권장 시기(window)에 든 항목을 서버가 먼저 넣는다 (brief.generate)
- 항목마다 근거 번호가 있어야 한다. 없거나 틀린 항목은 버린다 (brief.clean과 같은 방식)
- window 날짜는 LLM이 제안만 하고 서버가 검증한다: 계획을 만든 날 ~ 그 주 일요일 안이 아니면 버린다 (잘라 맞추지 않는다)
- LLM이 실패하면 농작업일정의 지금 작업과 지난주 못 끝낸 일로 기본 계획을 만든다 (status FALLBACK)
- 지난주 계획에서 window가 지나도록 못 끝낸 항목은 CARRIED로 바꾸고, 이번 주 계획 맨 앞에 다시 넣는다 (MAX_WEEK_CARRY까지)
"""
import logging
from datetime import date, timedelta

from django.db import IntegrityError, transaction

from farming import schedule as sch
from rag.dose_filter import mask_text

from . import brief, farmlog, locks
from .models import DailyTodo, PlanItem, WeeklyPlan

logger = logging.getLogger(__name__)

MAX_ITEMS = 7          # 한 주 계획 항목 상한
MAX_WEEK_CARRY = 2     # 이만큼 다음 주로 넘어온 항목은 더 넘기지 않는다
PLAN_TOOLS = ('farm_schedule', 'weekly_farm_info', 'weather', 'alerts')
FALLBACK_SUMMARY = '이번 주는 농작업일정에서 바로 확인되는 일만 정리했습니다.'
NO_PLAN = '이번 주에 새로 계획할 일이 없습니다.'
CARRIED_SUMMARY = '새로 계획할 일은 없고, 지난주에 못 끝낸 일이 남아 있습니다.'
DEFAULT_SUMMARY = '이번 주에 할 일을 정리했습니다.'
RESULT_LABEL = {'DONE': '끝냄', 'SKIPPED': '건너뜀', 'CARRIED': '못 끝냄', 'PLANNED': '못 끝냄'}

# 바뀌는 값(날짜·품목·일지)은 넣지 않는다 (프롬프트 캐시 유지). 그런 값은 question()에 넣는다
SYSTEM = """당신은 농사를 막 시작한 농업인을 돕는 '팜잇'의 농사 도우미입니다. 한 사람의 내 농사 하나를 보고 이번 주 계획을 세웁니다.

[일하는 순서]
1. 도구를 불러 자료를 봅니다. 도구는 입력이 없고, 이 사람의 품목·지역·날짜에 맞는 자료를 돌려줍니다. 필요한 도구는 한 번에 함께 부르세요.
2. 자료에서 이번 주에 할 일을 골라 아래 JSON 하나만 출력합니다.

[계획 규칙]
- 이번 주 안에 실제로 해야 하는 농작업만 고릅니다. 최대 7개, 중요한 순서.
- 항목마다 도구가 돌려준 [근거 n]의 번호를 sources에 넣습니다. 근거가 없는 일은 넣지 않습니다.
- window_start·window_end는 그 일을 하기 좋은 날짜 범위입니다. '계획 가능 기간' 안의 날짜(YYYY-MM-DD)만 씁니다. 지난 날짜는 쓰지 않습니다.
  날씨 예보에 비·추위가 있으면 그 전이나 뒤로 잡고, 근거가 없으면 기간 전체로 둡니다.
- 자료에 없는 숫자·시장 이름을 만들지 않습니다. 농약·비료의 사용량(희석 배수, 양)은 쓰지 않습니다.
- 지금 단계와 맞지 않는 일은 넣지 않습니다.
- '최근 농사 일지'에서 했음인 일은 다시 넣지 않고, 건너뜀인 일도 다시 권하지 않습니다.
- '지난주에서 넘어온 일'과 '오늘 할 일로 넘어온 일'은 이미 있으니 같은 일을 다시 넣지 않습니다.
- 할 일이 없으면 items를 빈 목록으로 두고 summary에 그렇게 적습니다. 억지로 만들지 않습니다.

[말투]
- 처음 농사짓는 사람이 읽습니다. 쉬운 말, 존댓말. title은 "~하세요"로 끝나는 한 문장(40자 이내), reason은 왜 이번 주인지 한두 문장.

[출력] 설명 없이 JSON 객체 하나만:
{"summary": "이번 주를 한 문장으로", "items": [{"title": "...", "reason": "...", "sources": [1], "window_start": "YYYY-MM-DD", "window_end": "YYYY-MM-DD"}]}"""


def monday(d):
    return d - timedelta(days=d.weekday())


def current(farm, today):
    """이번 주 계획 (없으면 None). LLM을 부르지 않는다."""
    return WeeklyPlan.objects.filter(farm=farm, week_start=monday(today)).first()


def _date(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def valid_window(start, end, today):
    """권장 시기 검증: 오늘 ≤ 시작 ≤ 끝 ≤ 이번 주 일요일. 틀리면 None, 맞으면 (시작, 끝)."""
    start, end = _date(start), _date(end)
    if start is None or end is None or not (today <= start <= end <= monday(today) + timedelta(days=6)):
        return None
    return start, end


def clean(data, evidence, today):
    """LLM의 JSON → (summary, [항목]). 근거 번호와 날짜가 맞는 항목만 남기고 약제 사용량을 치환한다. 형식이 틀리면 None."""
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        return None
    items, seen = [], set()
    for t in data['items']:
        if not isinstance(t, dict):
            continue
        title, reason = str(t.get('title') or '').strip(), str(t.get('reason') or '').strip()
        nums = brief.source_nums(t.get('sources'), evidence)   # 오늘 할 일과 같은 기준 (B-2)
        window = valid_window(t.get('window_start'), t.get('window_end'), today)
        if not title or not reason or not nums or window is None:
            continue
        title = mask_text(title)[0][:100]
        if title in seen:            # 같은 답 안의 같은 제목은 한 번만 (B-5)
            continue
        seen.add(title)
        items.append({'title': title, 'reason': mask_text(reason)[0][:500],
                      'window_start': window[0], 'window_end': window[1],
                      'sources': [brief._source(evidence[n]) for n in nums]})
    summary = mask_text(str(data.get('summary') or '').strip())[0][:300]
    return summary or (NO_PLAN if not items else ''), items     # 개수(최대 7개)는 넘어온 항목과 겹치는 것을 뺀 뒤 자른다


def last_week(farm, week_start):
    """지난 계획들에서 window가 지나도록 아직(PLANNED)인 항목 (이번 주에 다시 넣을 후보)."""
    return list(PlanItem.objects.filter(plan__farm=farm, plan__week_start__lt=week_start, state='PLANNED')
                .order_by('-plan__week_start', 'position'))


def question(farm, today, carried):
    week_end = monday(today) + timedelta(days=6)
    lines = brief.profile_lines(farm, today) + [f'계획 가능 기간: {today.isoformat()} ~ {week_end.isoformat()}']
    log = farmlog.recent_lines(farm, today)
    lines += [f'최근 농사 일지 ({farmlog.LOG_DAYS}일, 새것부터):', *log] if log else ['최근 농사 일지: 기록 없음']
    prev = WeeklyPlan.objects.filter(farm=farm, week_start__lt=monday(today)).order_by('-week_start').first()
    if prev:
        lines.append('지난주 계획 결과:')
        lines += [f'- {i.title} ({RESULT_LABEL[i.state]})' for i in prev.items.all()] or ['- 항목 없음']
    if carried:
        lines.append('지난주에서 넘어온 일 (이미 계획에 있음): ' + ' / '.join(i.title for i in carried))
    daily = farmlog.carried_titles(farm, today)
    if daily:
        lines.append('오늘 할 일로 넘어온 일 (이미 할 일에 있음): ' + ' / '.join(daily))
    return '\n'.join(lines)


def fallback(farm, today):
    """LLM 없이 만드는 기본 계획: 농작업일정에서 지금 걸친 작업 (window = 오늘 ~ 일요일)."""
    # 오늘 할 일의 기본 할 일과 같은 후보·같은 기준·같은 ref (B-3, 2~4차 리뷰)
    week_end = monday(today) + timedelta(days=6)
    items = [i | {'window_start': today, 'window_end': week_end}
             for i in farmlog.drop_known(brief.schedule_items(farm, today), farm, today)]
    return (FALLBACK_SUMMARY if items else NO_PLAN), items


def ensure(farm, today):
    """이번 주 계획을 돌려준다. 없으면 만든다 (주 1회 LLM). 이미 있으면 LLM을 부르지 않는다.
    같은 내 농사·같은 주를 두 요청이 동시에 처음 만들면 잠금으로 줄을 세워, 뒤 요청은 앞 요청이 만든 계획을 받는다 (B-4)."""
    existing = current(farm, today)
    if existing:
        return existing
    week_start = monday(today)
    with locks.named(f'plan:{farm.id}:{week_start.isoformat()}'):
        existing = current(farm, today)      # 잠금을 기다리는 동안 앞 요청이 만들었을 수 있다
        if existing:
            return existing
        return _create(farm, today)


def _create(farm, today):
    week_start, week_end = monday(today), monday(today) + timedelta(days=6)
    stale = last_week(farm, week_start)
    carried = [i for i in stale if i.carried_count < MAX_WEEK_CARRY]
    called = brief.call_agent(SYSTEM, question(farm, today, carried), farm, today, PLAN_TOOLS, label='plan')
    cleaned = clean(called[0], called[1], today) if called else None
    if cleaned:
        (summary, items), status, usage = cleaned, 'OK', called[2]
    else:
        if called:
            logger.warning('plan farm=%s 답 형식 오류', farm.id)
        (summary, items), status = fallback(farm, today), 'FALLBACK'
        usage = {'model': '', 'tool_calls': 0, 'input_tokens': 0, 'output_tokens': 0}
    task_rows = sch.load_rows(farm.item)
    try:
        with transaction.atomic():
            # LLM을 기다리는 동안 회원이 지난 항목을 끝냈거나 건너뛰었을 수 있다 (B-9).
            # 저장 직전에 잠그고 다시 읽어, 아직(PLANNED)인 것만 넘긴다. 끝냄·건너뜀을 CARRIED로 덮어쓰지 않는다
            still = list(PlanItem.objects.select_for_update().filter(pk__in=[i.pk for i in stale], state='PLANNED')
                         .order_by('-plan__week_start', 'position'))
            carried = [i for i in still if i.carried_count < MAX_WEEK_CARRY]
            # LLM을 기다리는 동안 끝냈거나 건너뛴 지난 항목은 LLM이 같은 제목을 새 항목으로 내도 넣지 않는다 (B2-2).
            # 그 일은 회원이 방금 처리한 것이다. 처리 시점과 상관없는 반복 작업은 막지 않는다 (이 목록만 본다)
            handled = set(PlanItem.objects.filter(pk__in=[i.pk for i in stale], state__in=['DONE', 'SKIPPED'])
                          .values_list('title', flat=True))
            rows, titles = [], set(handled)
            for i in carried:
                if i.title not in titles and len(rows) < MAX_ITEMS:
                    rows.append({'title': i.title, 'reason': i.reason, 'sources': i.sources, 'window_start': today,
                                 'window_end': week_end, 'carried_count': i.carried_count + 1, 'ref': i.ref})
                    titles.add(i.title)
            n_carried = len(rows)
            for t in items:          # 넘어온 항목과 겹치지 않는 새 항목으로 최대 7개까지 (B-5)
                if len(rows) >= MAX_ITEMS:
                    break
                if t['title'] not in titles:
                    rows.append(t)
                    titles.add(t['title'])
            new = rows[n_carried:]
            if not summary or summary == NO_PLAN:     # LLM이 요약을 비웠거나 "없다"고 했는데 넘어온 일이 있을 때
                summary = (CARRIED_SUMMARY if n_carried and not new else DEFAULT_SUMMARY) if rows else NO_PLAN
            plan = WeeklyPlan.objects.create(farm=farm, week_start=week_start, summary=summary, status=status, **usage)
            PlanItem.objects.filter(pk__in=[i.pk for i in still]).update(state='CARRIED')
            PlanItem.objects.bulk_create([PlanItem(plan=plan, position=n, task_key=farmlog.task_key(r['title'], task_rows), **r)
                                          for n, r in enumerate(rows, 1)])
    except IntegrityError:
        # 같은 주 계획이 이미 있으면(uk_weekly_plan: 잠금을 쓰지 않는 DB에서 동시에 만든 경우) 그것을 쓴다.
        # 그 밖의 무결성 오류는 감추지 않는다
        existing = current(farm, today)
        if existing is None:
            raise
        return existing
    logger.info('plan farm=%s week=%s status=%s items=%s carried=%s tool_calls=%s in=%s out=%s', farm.id, week_start,
                status, len(rows), n_carried, usage['tool_calls'], usage['input_tokens'], usage['output_tokens'])
    return plan


def due(farm, today):
    """오늘 할 일에 넣을 계획 항목: 오늘이 window 안이고 아직(PLANNED)이며, 아직 할 일로 나간 적 없는 것.
    오늘 새로 만든 아직인 할 일(다시 만들 때 지워질 것)로 나간 항목은 나간 적 없는 것으로 본다."""
    items = list(PlanItem.objects.filter(plan__farm=farm, state='PLANNED', window_start__lte=today,
                                         window_end__gte=today).order_by('position', 'id'))
    used = set(DailyTodo.objects.filter(plan_item__in=items)
               .exclude(brief__brief_date=today, state='OPEN', carry_count=0).values_list('plan_item_id', flat=True))
    return [i for i in items if i.id not in used]

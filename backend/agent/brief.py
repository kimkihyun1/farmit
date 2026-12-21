"""오늘 할 일 만들기 (K66, REQ-AGT-003~005). 내 농사 1건의 하루치 할 일을 에이전트(LLM 도구 호출)로 만들어 저장한다.

흐름: 도구 호출 반복(rag.llm.run_tools) → JSON 답 → 근거 없는 항목 제거 → 약제 사용량 치환 → 저장
- LLM이 부른 도구의 근거마다 번호를 붙여 두고, 할 일은 그 번호를 대야 한다. 번호가 없거나 틀린 할 일은 버린다
- LLM 호출이 실패하거나 답 형식이 틀리면 도구 결과만으로 기본 할 일을 만든다 (status FALLBACK). 홈이 비지 않게 하려는 것
- 같은 날 다시 만들면 같은 행을 고쳐 쓴다. 체크·건너뜀·미룸·넘어온 할 일은 그대로 두고 오늘 새로 만든 나머지만 바꾼다
- 지난날 못 한 일은 LLM과 상관없이 오늘로 넘긴다 (farmlog.to_carry). LLM이 실패해도 넘어온 일은 홈에 나온다
- 주간 계획(plan.py)에서 오늘이 권장 시기에 든 항목은 서버가 LLM 답보다 먼저 넣는다 (2026-12-21). LLM이 실패해도 나온다
"""
import json
import logging
import re
from datetime import timedelta

from django.db import transaction

from alerts.models import Alert
from farming import schedule as sch
from prices.models import Forecast
from rag import llm
from rag.dose_filter import mask_text
from rag.retrieve import format_evidence

from . import farmlog, plan, roadmap, tools
from .models import DailyBrief, DailyTodo, MyFarm

logger = logging.getLogger(__name__)

MAX_TODOS = 5
NO_TODO = '오늘은 새로 챙길 일이 없습니다.'
FALLBACK_SUMMARY = '오늘은 자료에서 바로 확인되는 일만 정리했습니다.'
CARRIED_SUMMARY = '새로 챙길 일은 없고, 지난번에 못 한 일이 남아 있습니다.'
PLANNED_SUMMARY = '새로 챙길 일은 없고, 이번 주 계획에 있는 일을 넣었습니다.'

SYSTEM = """당신은 농사를 막 시작한 농업인을 돕는 '팜잇'의 농사 도우미입니다. 한 사람의 내 농사 하나를 보고 오늘 할 일을 정리합니다.

[일하는 순서]
1. 도구를 불러 자료를 봅니다. 도구는 입력이 없고, 이 사람의 품목·지역·날짜에 맞는 자료를 돌려줍니다. 필요한 도구는 한 번에 함께 부르세요.
2. 자료에서 오늘 할 일을 골라 아래 JSON 하나만 출력합니다.

[할 일을 고르는 규칙]
- 오늘 또는 이번 주에 실제로 해야 하는 일만 고릅니다. 최대 5개, 중요한 순서.
- 할 일마다 도구가 돌려준 [근거 n]의 번호를 sources에 넣습니다. 근거가 없는 일은 넣지 않습니다.
- 자료에 없는 숫자·날짜·시장 이름을 만들지 않습니다. 숫자는 자료에 적힌 그대로 씁니다.
- 농약·비료의 사용량(희석 배수, 양)은 쓰지 않습니다.
- 지금 단계와 맞지 않는 일은 넣지 않습니다 (판매 중이 아니면 판매 시기, 준비 중이면 수확 등).
- '오늘로 넘어온 일'과 '이번 주 계획에서 오늘 넣은 일'은 이미 목록에 있으니 다시 넣지 않습니다.
- '최근 농사 일지'에서 했음인 일은 다시 넣지 않고, 건너뜀인 일도 다시 권하지 않습니다. 끝낸 일의 다음 단계 작업이 자료에 있으면 그 일을 고려합니다.
- 자료가 오래됐으면(가격 기준 주가 지났을 때 등) 이유에 그 사실을 적습니다.
- 할 일이 없으면 todos를 빈 목록으로 두고 summary에 그렇게 적습니다. 억지로 만들지 않습니다. '오늘로 넘어온 일'이나 '이번 주 계획에서 오늘 넣은 일'이 있으면 summary에 그 일도 함께 적습니다.

[말투]
- 처음 농사짓는 사람이 읽습니다. 쉬운 말, 존댓말. title은 "~하세요"로 끝나는 한 문장(40자 이내), reason은 왜 오늘인지 한두 문장.

[출력] 설명 없이 JSON 객체 하나만:
{"summary": "오늘을 한 문장으로", "todos": [{"title": "...", "reason": "...", "sources": [1, 2]}]}"""

STAGE_LABEL = {'PREPARE': '준비 중 (아직 심지 않음)', 'GROWING': '재배 중', 'SELLING': '판매 중 (수확했거나 저장해 두고 팔 것이 있음)'}
_JSON_RE = re.compile(r'\{.*\}', re.S)


def tool_defs(names=None):
    return [{'name': name, 'description': desc,
             'input_schema': {'type': 'object', 'properties': {}, 'additionalProperties': False}}
            for name, (desc, _) in tools.TOOLS.items() if names is None or name in names]


def profile_lines(farm, today):
    """오늘·품목·단계·물량·지역 (오늘 할 일과 주간 계획 질문이 함께 쓴다)."""
    profile = getattr(farm.user, 'userprofile', None)
    return [f'오늘: {today.isoformat()} ({tools.WEEKDAYS[today.weekday()]}요일)',
             f'품목: {farm.item.name}',
             f'단계: {STAGE_LABEL[farm.stage]}',
             f'예상 수확량·팔 물량: {farm.expected_volume_kg}kg' if farm.expected_volume_kg else '예상 수확량·팔 물량: 모름',
             f'지역: {profile.sido} {profile.sigungu}' if profile else '지역: 모름']


def question(farm, today, planned=()):
    """LLM에 보낼 사용자 메시지. 날짜처럼 바뀌는 값은 시스템 프롬프트가 아니라 여기에 넣는다 (캐시 유지).
    planned: 이번 주 계획에서 오늘 넣을 항목 (plan.due)"""
    lines = profile_lines(farm, today)
    log = farmlog.recent_lines(farm, today)
    lines += [f'최근 농사 일지 ({farmlog.LOG_DAYS}일, 새것부터):', *log] if log else ['최근 농사 일지: 기록 없음']
    carried = farmlog.carried_titles(farm, today)
    if carried:
        lines.append('오늘로 넘어온 일 (이미 목록에 있음): ' + ' / '.join(carried))
    if planned:
        lines.append('이번 주 계획에서 오늘 넣은 일 (이미 목록에 있음): ' + ' / '.join(i.title for i in planned))
    return '\n'.join(lines)


def _source(e):
    return {k: e[k] for k in ('title', 'source_label', 'url', 'source_type')}


def clean(data, evidence):
    """LLM의 JSON → (summary, [할 일]). 근거 번호가 맞는 항목만 남기고 약제 사용량을 치환한다. 형식이 틀리면 None."""
    if not isinstance(data, dict) or not isinstance(data.get('todos'), list):
        return None
    todos = []
    for t in data['todos']:
        if not isinstance(t, dict):
            continue
        title, reason = str(t.get('title') or '').strip(), str(t.get('reason') or '').strip()
        nums = [n for n in t.get('sources') or [] if isinstance(n, int) and n in evidence]
        if not title or not reason or not nums:
            continue
        todos.append({'title': mask_text(title)[0][:100], 'reason': mask_text(reason)[0][:500],
                      'sources': [_source(evidence[n]) for n in dict.fromkeys(nums)]})
    summary = mask_text(str(data.get('summary') or '').strip())[0][:300]
    return summary or (NO_TODO if not todos else ''), todos[:MAX_TODOS]


def call_agent(system, user_text, farm, today, names=None, label='brief'):
    """도구 호출 에이전트를 한 번 돌린다. 반환: (JSON dict 또는 None, {근거 번호: 근거}, 사용량 dict) 또는 None(LLM 실패).
    오늘 할 일과 주간 계획(plan.py)이 함께 쓴다. 근거 번호는 도구가 돌려준 순서대로 1부터 매긴다."""
    evidence = {}

    def execute(name, _input):
        found = [{**e, 'n': len(evidence) + i} for i, e in enumerate(tools.run(name, farm, today), 1)]
        evidence.update({e['n']: e for e in found})
        return format_evidence(found) or '자료 없음'

    try:
        results, calls = llm.run_tools(system, [{'role': 'user', 'content': user_text}], tool_defs(names), execute)
    except llm.LlmError as exc:
        logger.warning('%s farm=%s LLM 실패: %s', label, farm.id, exc.kind)
        return None
    match = _JSON_RE.search(results[-1].text)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        data = None
    usage = {'model': results[-1].model, 'tool_calls': len(calls),
             'input_tokens': sum(r.input_tokens + r.cache_read_tokens + r.cache_write_tokens for r in results),
             'output_tokens': sum(r.output_tokens for r in results)}
    return data, evidence, usage


def run_agent(farm, today, planned=()):
    """(summary, todos, 사용량 dict) 또는 None(LLM 실패·형식 오류)."""
    called = call_agent(SYSTEM, question(farm, today, planned), farm, today)
    cleaned = clean(called[0], called[1]) if called else None
    if called and cleaned is None:
        logger.warning('brief farm=%s 답 형식 오류', farm.id)
    if cleaned is None:
        return None
    return cleaned[0], cleaned[1], called[2]


def fallback(farm, today):
    """LLM 없이 도구 결과만으로 만드는 기본 할 일: 받은 알림 → 지금 시기 농작업 → 판매 추천 확인."""
    todos = []
    for e in tools.alerts(farm, today):
        first = next((line[2:] for line in e['text'].split('\n') if line.startswith('- 대비: ')), e['text'].split('\n')[0])
        todos.append({'title': f"{e['title']} 내용을 확인하고 대비하세요"[:100], 'reason': first[:500], 'sources': [_source(e)]})
    schedule = tools.farm_schedule(farm, today)
    if schedule:
        now, _ = roadmap.split(sch.load_rows(farm.item), today)
        for entry in now:
            if entry['kind'] == sch.KIND_WORK:
                todos.append({'title': f"{entry['task']} 시기입니다. 작업을 챙기세요"[:100],
                              'reason': f"농작업일정에서 {entry['period']}에 하는 작업입니다. 지역·품종에 따라 다를 수 있습니다.",
                              'sources': [_source(schedule[0])]})
    for e in tools.sale_recommendation(farm, today):
        todos.append({'title': '판매 추천에서 팔 시장과 시기를 확인하세요',
                      'reason': '판매 중인 품목이라 시장·주별 예상 수령액을 계산해 두었습니다.', 'sources': [_source(e)]})
    return (FALLBACK_SUMMARY if todos else NO_TODO), todos[:MAX_TODOS]


FALLBACK_RETRY = timedelta(hours=1)   # LLM 실패로 기본 할 일만 있는 묶음은 이 시간이 지나면 다시 만들어 본다


def needs_refresh(farm, existing, fresh_after, now):
    """오늘 것을 (다시) 만들어야 하면 그 계기('DAILY'·'WARNING'), 아니면 None.
    fresh_after: 오늘 아침 기준 시각(가격 수집이 끝난 뒤). existing: 오늘 묶음 또는 None

    - 오늘 것이 없다
    - 기준 시각 전에 만든 것이다 (회원이 이른 아침 홈에서 만든 것: 어제 수집 전 가격으로 만들어졌다)
    - LLM 실패로 기본 할 일만 있고 한 시간이 지났다
    - 그 뒤에 이 회원에게 기상특보 알림이 왔다 (REQ-AGT-005). 알림은 alert-consumer가 만든다
    - 판매 중인 예측 품목인데 그 뒤에 새 가격 예측이 나왔다 (월요일 아침 주간 예측)
    """
    if existing is None or existing.updated_at < fresh_after:
        return 'DAILY'
    if existing.status == 'FALLBACK':
        return 'DAILY' if now - existing.updated_at >= FALLBACK_RETRY else None
    if Alert.objects.filter(user=farm.user, special_event__event_type='WARNING',
                            created_at__gt=existing.updated_at).exists():
        return 'WARNING'
    if farm.stage == 'SELLING' and farm.item.is_forecast and \
            Forecast.objects.filter(item=farm.item, created_at__gt=existing.updated_at).exists():
        return 'DAILY'
    return None


def run_daily(today, fresh_after, now, force=False):
    """모든 내 농사의 오늘 할 일을 필요한 것만 만든다. 여러 번 불러도 된다 (멱등). 반환: {'made', 'fallback', 'failed'}"""
    farms = list(MyFarm.objects.select_related('item', 'user__userprofile').order_by('id'))
    existing = {b.farm_id: b for b in DailyBrief.objects.filter(farm__in=farms, brief_date=today)}
    count = {'made': 0, 'fallback': 0, 'failed': 0}
    for farm in farms:
        trigger = needs_refresh(farm, existing.get(farm.id), fresh_after, now) or ('DAILY' if force else None)
        if trigger is None:
            continue
        try:
            made = generate(farm, today, trigger)
        except Exception as exc:   # 한 건이 실패해도 나머지 회원 것은 만든다
            logger.exception('brief farm=%s 실패: %s', farm.id, type(exc).__name__)
            count['failed'] += 1
            continue
        count['made'] += 1
        count['fallback'] += made.status == 'FALLBACK'
    return count


def generate(farm, today, trigger):
    """오늘 할 일을 만들어 저장하고 DailyBrief를 돌려준다.
    순서: 남겨 둘 일 → 지난날에서 넘어온 일 → 이번 주 계획에서 오늘 window에 든 일 → 새 할 일 (최대 5개).
    같은 날 다시 부르면 체크·건너뜀·미룸·넘어온 일은 두고 오늘 새로 만든 아직인 일만 바꾼다.
    그 주 첫 생성이면 주간 계획을 먼저 만든다 (plan.ensure, 주 1회 LLM). 오늘 할 일 LLM 호출은 매번 1회다."""
    plan.ensure(farm, today)
    planned = plan.due(farm, today)
    result = run_agent(farm, today, planned)
    if result:
        summary, todos, usage = result
        status = 'OK'
    else:
        summary, todos = fallback(farm, today)
        status, usage = 'FALLBACK', {'model': '', 'tool_calls': 0, 'input_tokens': 0, 'output_tokens': 0}
    with transaction.atomic():
        brief, _ = DailyBrief.objects.update_or_create(
            farm=farm, brief_date=today, defaults={'status': status, 'summary': summary, 'trigger': trigger, **usage})
        brief.todos.filter(state='OPEN', carry_count=0).delete()
        kept = list(brief.todos.all())
        titles = {t.title for t in kept}
        carried = []
        for t in farmlog.to_carry(farm, today):
            if t.title not in titles and len(kept) + len(carried) < MAX_TODOS:
                carried.append(farmlog.carried_copy(t, brief, len(kept) + len(carried) + 1))
                titles.add(t.title)
        from_plan = []
        for item in planned:
            if item.title not in titles and len(kept) + len(carried) + len(from_plan) < MAX_TODOS:
                from_plan.append(DailyTodo(brief=brief, position=len(kept) + len(carried) + len(from_plan) + 1,
                                           title=item.title, reason=item.reason, sources=item.sources, plan_item=item))
                titles.add(item.title)
        start = len(kept) + len(carried) + len(from_plan)
        fresh = [t for t in todos if t['title'] not in titles][:MAX_TODOS - start]
        DailyTodo.objects.bulk_create(carried + from_plan + [DailyTodo(brief=brief, position=start + i, **t)
                                                             for i, t in enumerate(fresh, 1)])
        if summary == NO_TODO and (carried or from_plan or any(t.state == 'OPEN' for t in kept)):   # 아래에 할 일이 있는데 "없다"고 하지 않게
            brief.summary = PLANNED_SUMMARY if from_plan and not carried else CARRIED_SUMMARY
            brief.save(update_fields=['summary'])
    logger.info('brief farm=%s date=%s status=%s trigger=%s todos=%s carried=%s planned=%s tool_calls=%s in=%s out=%s', farm.id, today,
                status, trigger, start + len(fresh), len(carried), len(from_plan), usage['tool_calls'], usage['input_tokens'], usage['output_tokens'])
    return brief

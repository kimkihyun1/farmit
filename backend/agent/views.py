"""내 농사·오늘 할 일 API (docs/api.md 2.11, REQ-AGT-001~004, 006). 남의 것은 404."""
import logging
import re
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.responses import error, ok
from chat.limits import over_limit, remaining_today, seconds_to_midnight
from chat.models import ChatMessage, ChatSession
from chat.prompts import DISCLAIMER
from codes.models import Item
from farming import schedule as sch
from farming.views import NO_SCHEDULE, SOURCE
from prices.views import KST, _kst_iso, _today_kst
from rag.llm import LlmError
from rag.store import StoreUnavailable

from . import brief
from . import farmlog
from . import locks
from . import plan as pl
from . import explain as ex
from . import roadmap as rm
from .models import DailyBrief, DailyTodo, FarmLog, MyFarm

logger = logging.getLogger(__name__)
MAX_FARMS = 5
EXPLAIN_CACHE_SECONDS = 60 * 60 * 24
STAGE_LABELS = dict(MyFarm.STAGES)


class FarmPatchSerializer(serializers.Serializer):
    stage = serializers.ChoiceField(choices=list(STAGE_LABELS), default='GROWING')
    expected_volume_kg = serializers.DecimalField(max_digits=12, decimal_places=1, min_value=Decimal('0.1'),
                                                  required=False, allow_null=True)


class FarmSerializer(FarmPatchSerializer):
    item_id = serializers.IntegerField(min_value=1, max_value=2 ** 31 - 1)

    def validate_item_id(self, value):
        if not Item.objects.filter(pk=value).exists():
            raise serializers.ValidationError('없는 품목입니다.')
        return value


def farm_data(farm):
    volume = farm.expected_volume_kg
    return {'id': farm.id, 'item_id': farm.item_id, 'item_name': farm.item.name,
            'is_forecast': farm.item.is_forecast, 'stage': farm.stage, 'stage_label': STAGE_LABELS[farm.stage],
            'expected_volume_kg': float(volume) if volume is not None else None,
            'created_at': _kst_iso(farm.created_at)}


def _mine(user):
    return MyFarm.objects.filter(user=user).select_related('item')


def _bad(details):
    return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', details)


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def farms(request):
    if request.method == 'GET':
        return ok([farm_data(f) for f in _mine(request.user).order_by('created_at', 'id')])
    s = FarmSerializer(data=request.data)
    if not s.is_valid():
        return _bad(s.errors)
    v = s.validated_data
    if _mine(request.user).filter(item_id=v['item_id']).exists():
        return error(409, 'CONFLICT', '이미 등록한 품목입니다.')
    if _mine(request.user).count() >= MAX_FARMS:
        return _bad({'item_id': [f'내 농사는 {MAX_FARMS}개까지 등록할 수 있습니다.']})
    try:
        with transaction.atomic():
            farm = MyFarm.objects.create(user=request.user, item_id=v['item_id'], stage=v['stage'],
                                         expected_volume_kg=v.get('expected_volume_kg'))
    except IntegrityError:   # 같은 요청이 동시에 두 번 온 경우 (uk_my_farm)
        return error(409, 'CONFLICT', '이미 등록한 품목입니다.')
    return ok(farm_data(_mine(request.user).get(pk=farm.pk)), status=201)


@api_view(['PATCH', 'DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def farm_detail(request, farm_id):
    farm = _mine(request.user).filter(pk=farm_id).first()
    if farm is None:
        return error(404, 'NOT_FOUND', '없는 내 농사입니다.')
    if request.method == 'DELETE':
        farm.delete()
        return Response(status=204)
    s = FarmPatchSerializer(data=request.data, partial=True)
    if not s.is_valid():
        return _bad(s.errors)
    for key, value in s.validated_data.items():
        setattr(farm, key, value)
    farm.save()
    return ok(farm_data(farm))


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def farm_roadmap(request, farm_id):
    """전체 일정 보기 (REQ-AGT-002): 지금 걸친 작업과 앞으로 1년 안에 시작할 농작업."""
    farm = _mine(request.user).filter(pk=farm_id).first()
    if farm is None:
        return error(404, 'NOT_FOUND', '없는 내 농사입니다.')
    today = _today_kst()
    rows = sch.load_rows(farm.item)
    now, upcoming = rm.split(rows, today)
    meta = {'today': today.isoformat(), **SOURCE, **({} if rows else {'message': NO_SCHEDULE})}
    return ok({'farm': farm_data(farm), 'available': bool(rows), 'now': now, 'upcoming': upcoming}, meta)


# ── 주간 계획 (REQ-AGT-011) ──────────────────────────────────


def plan_data(p):
    return {'week_start': p.week_start.isoformat(), 'week_end': (p.week_start + timedelta(days=6)).isoformat(),
            'status': p.status, 'summary': p.summary, 'created_at': _kst_iso(p.created_at),
            'items': [{'id': i.id, 'title': i.title, 'reason': i.reason, 'sources': i.sources,
                       'window_start': i.window_start.isoformat(), 'window_end': i.window_end.isoformat(),
                       'state': i.state, 'carried_count': i.carried_count} for i in p.items.all()]}


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def farm_plan(request, farm_id):
    """이번 주 계획. 저장된 것만 읽는다 (계획은 그 주 첫 오늘 할 일을 만들 때 함께 만든다). 없으면 plan null."""
    farm = _mine(request.user).filter(pk=farm_id).first()
    if farm is None:
        return error(404, 'NOT_FOUND', '없는 내 농사입니다.')
    today = _today_kst()
    p = pl.current(farm, today)
    return ok({'farm': farm_data(farm), 'plan': plan_data(p) if p else None}, {'today': today.isoformat()})


# ── 농사 일지 달력 (REQ-AGT-012) ──────────────────────────────────
MONTH_RE = re.compile(r'^(\d{4})-(0[1-9]|1[0-2])$')
MIN_YEAR, MAX_YEAR = 2000, 2100   # 달력으로 볼 수 있는 해 (0000-01·9999-12에서 날짜 계산이 넘치던 문제, B-7)


def month_log(farm, first, today):
    """first가 1일인 한 달의 날짜별 했음·건너뜀(일지)과 못 한 일·아직(할 일). 기록이 있는 날만, 날짜 순."""
    nxt = (first + timedelta(days=32)).replace(day=1)
    days = {}

    def day(d):
        return days.setdefault(d, {'date': d.isoformat(), 'done': [], 'skipped': [], 'missed': [], 'open': []})

    for r in FarmLog.objects.filter(farm=farm, log_date__gte=first, log_date__lt=nxt).order_by('log_date', 'id'):
        day(r.log_date)['done' if r.result == 'DONE' else 'skipped'].append({'title': r.text, 'task_key': r.task_key})
    todos = (DailyTodo.objects.filter(brief__farm=farm, brief__brief_date__gte=first, brief__brief_date__lt=nxt,
                                      brief__brief_date__lte=today, state__in=['OPEN', 'POSTPONED'])
             .select_related('brief').order_by('brief__brief_date', 'position', 'id'))
    carried = set(DailyTodo.objects.filter(carried_from__in=todos).values_list('carried_from_id', flat=True))
    for t in todos:
        d = t.brief.brief_date
        if d == today:   # 오늘은 하루가 남았다: 못 한 일이 아니라 아직
            day(d)['open'].append({'title': t.title, 'state': t.state})
        else:
            day(d)['missed'].append({'title': t.title, 'state': t.state, 'carried': t.id in carried})
    return [days[d] for d in sorted(days)]


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def farm_log(request, farm_id):
    """농사 일지 달력. 저장된 일지·할 일만 읽는다 (LLM 없음)."""
    farm = _mine(request.user).filter(pk=farm_id).first()
    if farm is None:
        return error(404, 'NOT_FOUND', '없는 내 농사입니다.')
    today = _today_kst()
    month = request.query_params.get('month') or today.strftime('%Y-%m')
    m = MONTH_RE.match(month)
    if m is None:
        return _bad({'month': ['YYYY-MM 형식이어야 합니다.']})
    if not MIN_YEAR <= int(m[1]) <= MAX_YEAR:
        return _bad({'month': [f'{MIN_YEAR}~{MAX_YEAR}년만 볼 수 있습니다.']})
    first = date(int(m[1]), int(m[2]), 1)
    return ok({'farm': farm_data(farm), 'month': month, 'days': month_log(farm, first, today)}, {'today': today.isoformat()})


# ── 오늘 할 일 (REQ-AGT-003, 004) ──────────────────────────────────


def todo_data(todo):
    return {'id': todo.id, 'title': todo.title, 'reason': todo.reason, 'sources': todo.sources,
            'done': todo.done_at is not None, 'done_at': _kst_iso(todo.done_at) if todo.done_at else None,
            'state': todo.state, 'carry_count': todo.carry_count, 'prompt': farmlog.prompt(todo),
            'window_end': todo.plan_item.window_end.isoformat() if todo.plan_item else None}


def with_todos(briefs):
    """할 일과 그 넘어온 원본·계획 항목을 미리 읽는다: 내 농사가 몇 개든 쿼리 수가 같다 (B-8)"""
    return briefs.prefetch_related(Prefetch('todos', queryset=DailyTodo.objects.select_related('carried_from', 'plan_item')))


def brief_data(b):
    """b는 with_todos()로 읽은 것이어야 한다 (b.todos.all()이 미리 읽은 것을 쓴다)"""
    return {'date': b.brief_date.isoformat(), 'status': b.status, 'summary': b.summary,
            'created_at': _kst_iso(b.created_at),
            'todos': [todo_data(t) for t in b.todos.all()]}


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def briefs_today(request):
    """내 농사별 오늘 할 일. 저장된 것만 읽는다 (LLM을 부르지 않는다)."""
    today = _today_kst()
    farms_ = list(_mine(request.user).order_by('created_at', 'id'))
    briefs = {b.farm_id: b for b in with_todos(DailyBrief.objects.filter(farm__in=farms_, brief_date=today))}
    data = [{'farm': farm_data(f), 'brief': brief_data(briefs[f.id]) if f.id in briefs else None} for f in farms_]
    return ok(data, {'today': today.isoformat(), 'disclaimer': DISCLAIMER})


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def farm_brief(request, farm_id):
    """오늘 것이 없을 때만 만든다 (내 농사 하나에 하루 한 번: 비용 보호)."""
    farm = _mine(request.user).select_related('user__userprofile').filter(pk=farm_id).first()
    if farm is None:
        return error(404, 'NOT_FOUND', '없는 내 농사입니다.')
    today = _today_kst()
    mine = with_todos(DailyBrief.objects.filter(farm=farm, brief_date=today))
    if mine.exists():
        return ok(brief_data(mine.get()))
    try:   # 다른 탭·아침 배치가 동시에 만들고 있으면 기다렸다가 그것을 받는다 (LLM은 한 번만, B-4)
        _, created = brief.generate_once(farm, today, lambda current: None if current else 'MANUAL')
    except locks.Busy:
        return error(503, 'SERVICE_UNAVAILABLE', '오늘 할 일을 만드는 중입니다. 잠시 후 다시 열어 주세요.')
    return ok(brief_data(mine.get()), status=201 if created else 200)


class TodoSerializer(serializers.Serializer):
    # done(true/false)은 예전 방식이라 그대로 받는다. state가 있으면 state를 따른다
    done = serializers.BooleanField(required=False)
    state = serializers.ChoiceField(choices=[s for s, _ in DailyTodo.STATES], required=False)

    def validate(self, attrs):
        if 'state' not in attrs and 'done' not in attrs:
            raise serializers.ValidationError({'state': ['done 또는 state가 필요합니다.']})
        return attrs


@api_view(['PATCH'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def todo_detail(request, todo_id):
    """할 일 체크·건너뜀·내일로 미룸. 끝냄·건너뜀은 농사 일지에 남고, 되돌리면 지운다 (farmlog.set_state)."""
    todo = (DailyTodo.objects.select_related('brief__farm__item', 'carried_from', 'plan_item')
            .filter(pk=todo_id, brief__farm__user=request.user).first())
    if todo is None:
        return error(404, 'NOT_FOUND', '없는 할 일입니다.')
    s = TodoSerializer(data=request.data)
    if not s.is_valid():
        return _bad(s.errors)
    v = s.validated_data
    state = v.get('state') or ('DONE' if v['done'] else 'OPEN')
    now = timezone.now()   # 시각을 한 번만 읽는다: 체크 시각과 일지 날짜가 자정을 사이에 두고 갈라지지 않게 (B-11)
    farmlog.set_state(todo, state, now, now.astimezone(KST).date())
    return ok(todo_data(todo))


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def todo_explain(request, todo_id):
    """할 일 방법 설명 (REQ-AGT-006). 채팅 하루 한도에 들어가도록 채팅 기록으로 남긴다 (증상 진단과 같은 방식).
    같은 할 일을 다시 누르면 저장해 둔 설명을 주고 한도를 쓰지 않는다. 실패하면 기록을 지워 한도를 돌려준다."""
    user = request.user
    todo = (DailyTodo.objects.select_related('brief__farm__item')
            .filter(pk=todo_id, brief__farm__user=user).first())
    if todo is None:
        return error(404, 'NOT_FOUND', '없는 할 일입니다.')
    key = f'agent:explain:{todo.id}'
    hit = cache.get(key)
    if hit:
        return ok({**hit, 'cached': True}, {'remaining_today': remaining_today(user)})
    with transaction.atomic():
        get_user_model().objects.select_for_update().filter(pk=user.pk).first()   # 동시 요청이 한도를 함께 넘지 않게
        if over_limit(user):
            wait = seconds_to_midnight()
            res = error(429, 'CHAT_DAILY_LIMIT', f'오늘 질문 {settings.LLM_DAILY_LIMIT}회를 모두 썼습니다. 내일 다시 이용해 주세요.',
                        {'retry_after_seconds': wait})
            res['Retry-After'] = str(wait)
            return res
        shown = f'[할 일 설명] {todo.brief.farm.item.name}: {todo.title}'
        session = ChatSession.objects.create(user=user, title=shown[:40])
        ChatMessage.objects.create(session=session, role='user', content=shown)
    try:
        result, usage = ex.explain(todo)
    except StoreUnavailable:
        session.delete()
        return error(503, 'SERVICE_UNAVAILABLE', '자료 검색을 잠시 쓸 수 없습니다.')
    except LlmError as e:
        session.delete()
        if e.kind == 'timeout':
            return error(504, 'UPSTREAM_TIMEOUT', '설명을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.')
        logger.warning('explain llm error kind=%s', e.kind)
        return error(502, 'UPSTREAM_ERROR', '설명을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.')
    except Exception:       # 어떤 실패든 답 없는 기록이 남아 한도만 줄지 않게 한다
        session.delete()
        raise
    if not usage:           # 자료가 없어 LLM을 부르지 않았다: 한도를 쓰지 않는다
        session.delete()
        return ok({**result, 'cached': False}, {'remaining_today': remaining_today(user)})
    ChatMessage.objects.create(
        session=session, role='assistant', content=result['explanation'] or result['message'], intent='재배',
        sources=result['sources'], input_tokens=sum(r.input_tokens + r.cache_read_tokens + r.cache_write_tokens for r in usage),
        output_tokens=sum(r.output_tokens for r in usage), latency_ms=sum(r.latency_ms for r in usage))
    if result['explanation']:
        cache.set(key, result, EXPLAIN_CACHE_SECONDS)
    return ok({**result, 'cached': False}, {'remaining_today': remaining_today(user)})

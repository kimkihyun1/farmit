"""내 농사·오늘 할 일 API (docs/api.md 2.11, REQ-AGT-001~004). 남의 것은 404."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.responses import error, ok
from chat.prompts import DISCLAIMER
from codes.models import Item
from farming import schedule as sch
from farming.views import NO_SCHEDULE, SOURCE
from prices.views import _kst_iso, _today_kst

from . import brief
from . import roadmap as rm
from .models import DailyBrief, DailyTodo, MyFarm

MAX_FARMS = 5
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


# ── 오늘 할 일 (REQ-AGT-003, 004) ──────────────────────────────────


def todo_data(todo):
    return {'id': todo.id, 'title': todo.title, 'reason': todo.reason, 'sources': todo.sources,
            'done': todo.done_at is not None, 'done_at': _kst_iso(todo.done_at) if todo.done_at else None}


def brief_data(b):
    return {'date': b.brief_date.isoformat(), 'status': b.status, 'summary': b.summary,
            'created_at': _kst_iso(b.created_at), 'todos': [todo_data(t) for t in b.todos.all()]}


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def briefs_today(request):
    """내 농사별 오늘 할 일. 저장된 것만 읽는다 (LLM을 부르지 않는다)."""
    today = _today_kst()
    farms_ = list(_mine(request.user).order_by('created_at', 'id'))
    briefs = {b.farm_id: b for b in DailyBrief.objects.filter(farm__in=farms_, brief_date=today).prefetch_related('todos')}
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
    existing = DailyBrief.objects.filter(farm=farm, brief_date=today).first()
    if existing:
        return ok(brief_data(existing))
    return ok(brief_data(brief.generate(farm, today, 'MANUAL')), status=201)


class TodoSerializer(serializers.Serializer):
    done = serializers.BooleanField()


@api_view(['PATCH'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def todo_detail(request, todo_id):
    todo = DailyTodo.objects.filter(pk=todo_id, brief__farm__user=request.user).first()
    if todo is None:
        return error(404, 'NOT_FOUND', '없는 할 일입니다.')
    s = TodoSerializer(data=request.data)
    if not s.is_valid():
        return _bad(s.errors)
    if s.validated_data['done'] != (todo.done_at is not None):
        todo.done_at = timezone.now() if s.validated_data['done'] else None
        todo.save(update_fields=['done_at'])
    return ok(todo_data(todo))

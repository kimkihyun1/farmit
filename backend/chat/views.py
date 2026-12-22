"""채팅 API (Y13). POST /api/chat/messages는 SSE(text/event-stream)로 답한다.

SSE 이벤트 (docs/api.md 2.7): session → status* → intent → delta* → sources → done  (실패하면 error)
요청 단계의 오류(입력·인증·CSRF·한도·없는 대화)는 스트림을 열기 전에 일반 JSON 오류로 답한다.
"""
import json
import logging
import time
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.http import StreamingHttpResponse
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.responses import error, ok
from chat import prompts as P
from chat import service
from chat.limits import lock_member, over_limit, remaining_today, seconds_to_midnight
from chat.models import ChatMessage, ChatSession
from codes.models import Item, Market
from prices.forecast_views import compute_recommendation
from prices.views import _kst_iso, _today_kst
from rag.llm import MAX_IMAGE_CHARS, LlmError, parse_image
from rag.store import StoreUnavailable

logger = logging.getLogger(__name__)
MAX_QUESTION = 1000


class MessageSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=MAX_QUESTION, trim_whitespace=True, required=False, allow_blank=True)
    # 작물 사진 1장 (REQ-CHT-010). 저장하지 않고 LLM에만 넘긴다
    image = serializers.CharField(required=False, max_length=MAX_IMAGE_CHARS)
    session_id = serializers.IntegerField(required=False, min_value=1, max_value=2 ** 63 - 1)
    item_id = serializers.IntegerField(required=False, min_value=1, max_value=2 ** 31 - 1)
    # 화면에서 보던 시장 (시세 상담 근거에 쓴다, 선택)
    market_id = serializers.CharField(required=False, max_length=6)

    def validate_image(self, value):
        image = parse_image(value)
        if image is None:
            raise serializers.ValidationError('jpeg·png·webp 사진만 올릴 수 있습니다.')
        return image

    def validate(self, attrs):
        if not attrs.get('message'):
            if 'image' not in attrs:
                raise serializers.ValidationError({'message': ['질문을 입력해 주세요.']})
            attrs['message'] = P.PHOTO_QUESTION
        return attrs


def _sse(event, data):
    return f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'


def _recommend(user, item, volume, desired):
    """채팅 판매 상담 → 판매 추천 계산 (prices, Y08). 희망 날짜가 있으면 그 주를 표시한다."""
    v = {'volume_kg': Decimal(str(volume))}
    if desired:
        v['desired_week'] = desired
    return compute_recommendation(user, item, v)


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def messages(request):
    """질문 보내기 → SSE 답변 (REQ-CHT-001~005, REQ-NFR-008)."""
    s = MessageSerializer(data=request.data)
    if not s.is_valid():
        return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', s.errors)
    v = s.validated_data
    user = request.user
    session = None
    item = None
    if 'item_id' in v:
        item = Item.objects.filter(pk=v['item_id']).first()
        if item is None:
            return error(404, 'NOT_FOUND', '없는 품목입니다.')
    market = None
    if 'market_id' in v:
        market = Market.objects.filter(pk=v['market_id']).first()
        if market is None:
            return error(404, 'NOT_FOUND', '없는 시장입니다.')

    with transaction.atomic():
        lock_member(user)
        if 'session_id' in v:
            # 질문을 저장할 때까지 대화 행도 잠근다 → 그사이 다른 탭에서 지운 대화에 질문 글이 남지 않는다.
            # 잠그는 순서는 항상 회원 → 대화 (회원 탈퇴도 같다. 삭제·답변 저장은 대화만 잠가 교착이 없다)
            session = ChatSession.objects.select_for_update().filter(
                pk=v['session_id'], user=user, deleted_at=None).first()
            if session is None:  # 남의 대화도 404 (존재를 숨긴다)
                return error(404, 'NOT_FOUND', '없는 대화입니다.')
        if over_limit(user):
            wait = seconds_to_midnight()
            res = error(429, 'CHAT_DAILY_LIMIT',
                        f'오늘 질문 {settings.LLM_DAILY_LIMIT}회를 모두 썼습니다. 내일 다시 이용해 주세요.',
                        {'retry_after_seconds': wait})
            res['Retry-After'] = str(wait)
            return res
        history = []
        # 사진은 저장하지 않는다. 기록에는 사진을 올린 질문이라는 표시만 남긴다
        saved = (P.PHOTO_PREFIX if 'image' in v else '') + v['message']
        if session is None:
            session = ChatSession.objects.create(user=user, title=saved[:40])
        else:
            history = [{'role': m.role, 'content': m.content}
                       for m in session.messages.order_by('-created_at', '-id')[:service.HISTORY_TURNS]][::-1]
        ChatMessage.objects.create(session=session, role='user', content=saved)
    remaining = remaining_today(user)  # 이번 질문을 뺀 값. 관리자는 None

    def events():
        started = time.monotonic()
        yield _sse('session', {'session_id': session.id, 'remaining_today': remaining})
        try:
            for name, data in service.run(user, v['message'], item, history, _today_kst(), _recommend, market,
                                          v.get('image')):
                if name != 'final':
                    if name == 'intent':
                        data = {**data, 'intent_label': P.INTENT_LABELS[data['intent']]}
                    yield _sse(name, data)
                    continue
                usage = data['usage']
                msg = session.add_answer(
                    content=data['answer'], intent=data['intent'],
                    sources=data['sources'], input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                    latency_ms=int((time.monotonic() - started) * 1000))
                if msg is None:   # 답변을 만드는 사이 탈퇴했다
                    yield _sse('error', {'code': 'NOT_FOUND', 'message': '없는 대화입니다.'})
                    return
                yield _sse('sources', {'sources': data['sources']})
                done = {'message_id': msg.id, 'session_id': session.id, 'intent': data['intent'],
                        'intent_label': P.INTENT_LABELS[data['intent']], 'answer': data['answer'],
                        'sources': data['sources'], 'remaining_today': remaining, 'cached': data['cached']}
                if 'guide_links' in data:
                    done['guide_links'] = data['guide_links']
                if data.get('need_crop'):   # 사진의 작물을 되물었다 (REQ-CHT-010). 화면이 다음 질문에 같은 사진을 함께 보낸다
                    done['need_crop'] = True
                if 'recommendation' in data:
                    done['recommendation'] = data['recommendation']
                yield _sse('done', done)
        except LlmError as e:
            code = 'UPSTREAM_TIMEOUT' if e.kind == 'timeout' else 'UPSTREAM_ERROR'
            logger.warning('chat llm error kind=%s', e.kind)
            yield _sse('error', {'code': code, 'message': '답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.'})
        except StoreUnavailable:
            yield _sse('error', {'code': 'SERVICE_UNAVAILABLE', 'message': '자료 검색을 잠시 쓸 수 없습니다.'})
        except Exception:  # 스트림이 열린 뒤라 DRF 예외 처리기가 못 잡는다. 화면이 멈추지 않게 error를 보낸다
            logger.exception('chat stream failed session=%s', session.id)
            yield _sse('error', {'code': 'INTERNAL_ERROR', 'message': '잠시 후 다시 시도해 주세요.'})

    res = StreamingHttpResponse(events(), content_type='text/event-stream; charset=utf-8')
    res['Cache-Control'] = 'no-cache'
    res['X-Accel-Buffering'] = 'no'   # Nginx가 모아 보내지 않게 (배포)
    return res


def _page_params(request):
    try:
        page = int(request.query_params.get('page', 1))
        size = int(request.query_params.get('size', 20))
    except ValueError:
        return None
    if page < 1 or not 1 <= size <= 100:
        return None
    return page, size


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def sessions(request):
    """이전 대화 목록, 최근 순 (REQ-CHT-008)."""
    params = _page_params(request)
    if params is None:
        return error(400, 'INVALID_PARAMETER', 'page는 1 이상, size는 1~100입니다.')
    page, size = params
    qs = ChatSession.objects.filter(user=request.user, deleted_at=None).order_by('-created_at', '-id')
    total = qs.count()
    rows = [{'id': s.id, 'title': s.title, 'created_at': _kst_iso(s.created_at)}
            for s in qs[(page - 1) * size: page * size]]
    return ok(rows, {'page': page, 'size': size, 'total': total})


def message_data(m):
    return {'id': m.id, 'role': m.role, 'content': m.content, 'intent': m.intent,
            'intent_label': P.INTENT_LABELS.get(m.intent) if m.intent else None,
            'sources': m.sources, 'created_at': _kst_iso(m.created_at)}


@api_view(['GET', 'DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def session_detail(request, session_id):
    """대화 내용 보기·삭제 (REQ-CHT-008). 남의 대화와 지운 대화는 404."""
    s = ChatSession.objects.filter(pk=session_id, user=request.user, deleted_at=None).first()
    if s is None or (request.method == 'DELETE' and not s.erase()):   # erase False = 동시에 온 다른 삭제가 먼저 지웠다
        return error(404, 'NOT_FOUND', '없는 대화입니다.')
    if request.method == 'DELETE':
        return Response(status=204)
    msgs = [message_data(m) for m in s.messages.order_by('created_at', 'id')]
    return ok({'id': s.id, 'title': s.title, 'created_at': _kst_iso(s.created_at), 'messages': msgs})

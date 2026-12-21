"""커뮤니티 게시판 API (docs/api.md 2.12, REQ-COM-001~004).

읽기는 비회원도, 쓰기는 회원만. 글은 공개라 남의 글·댓글을 고치거나 지우면 403(존재를 숨기지 않는다).
관리자(is_staff)는 남의 글·댓글을 지울 수 있고, 건의사항에 상태·답변을 단다.
"""
from django.db import IntegrityError
from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from alerts.views import MAX_SIZE, positive_int
from api.responses import error, ok
from prices.views import _kst_iso

from .models import Comment, Post

STATUS_LABELS = dict(Post.STATUSES)
STAFF_NAME = '운영자'


class PostSerializer(serializers.Serializer):
    board = serializers.ChoiceField(choices=[b for b, _ in Post.BOARDS])
    title = serializers.CharField(max_length=100)          # 앞뒤 공백을 지운 뒤 빈 값이면 오류 (trim_whitespace 기본)
    content = serializers.CharField(max_length=5000)


class PostEditSerializer(PostSerializer):
    board = None   # 게시판은 못 바꾼다 (본문에 와도 무시한다)

    def validate(self, attrs):
        # 바꿀 수 있는 것은 제목·본문뿐. 둘 다 없으면({}·{"board": ...}·{"status": ...}) 거절한다 (C-5)
        if not attrs:
            raise serializers.ValidationError('title이나 content 중 하나는 있어야 합니다.')
        return attrs


class AnswerSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=list(STATUS_LABELS), required=False)
    answer = serializers.CharField(max_length=2000, required=False, allow_blank=True)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('status나 answer 중 하나는 있어야 합니다.')
        return attrs


class CommentSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=1000)


def author_name(user):
    """글쓴이 표시 이름. 로그인 아이디를 그대로 보이지 않게 앞 일부(최대 3자)만 남기고 가린다."""
    if user.is_staff:
        return STAFF_NAME
    name = user.username
    keep = min(3, max(1, len(name) // 2))
    return name[:keep] + '*' * max(1, len(name) - keep)


def _is_mine(request, obj):
    return request.user.is_authenticated and obj.user_id == request.user.id


def _can_delete(request, obj):
    return _is_mine(request, obj) or (request.user.is_authenticated and request.user.is_staff)


def _suggest_fields(post):
    if post.board != 'SUGGEST':
        return {'status': None, 'status_label': None}
    return {'status': post.status, 'status_label': STATUS_LABELS.get(post.status)}


def comment_data(request, c):
    return {'id': c.id, 'content': c.content, 'author': author_name(c.user), 'is_mine': _is_mine(request, c),
            'can_delete': _can_delete(request, c), 'created_at': _kst_iso(c.created_at)}


def post_item(post):
    return {'id': post.id, 'board': post.board, 'title': post.title, 'author': author_name(post.user),
            'comment_count': post.comment_count, **_suggest_fields(post), 'has_answer': bool(post.answer),
            'created_at': _kst_iso(post.created_at)}


def post_data(request, post):
    is_suggest = post.board == 'SUGGEST'
    comments = post.comments.select_related('user').order_by('created_at', 'id')
    return {'id': post.id, 'board': post.board, 'title': post.title, 'content': post.content,
            'author': author_name(post.user), 'is_mine': _is_mine(request, post),
            'can_delete': _can_delete(request, post),
            'can_answer': is_suggest and request.user.is_authenticated and request.user.is_staff,
            **_suggest_fields(post),
            'answer': post.answer if is_suggest else None,
            'answered_at': _kst_iso(post.answered_at) if is_suggest else None,
            'created_at': _kst_iso(post.created_at), 'updated_at': _kst_iso(post.updated_at),
            'edited_at': _kst_iso(post.edited_at),
            'comments': [comment_data(request, c) for c in comments]}


def _bad(details):
    return error(400, 'VALIDATION_ERROR', '입력값을 확인해 주세요.', details)


def _forbidden():
    return error(403, 'FORBIDDEN', '내가 쓴 글·댓글만 고치거나 지울 수 있습니다.')


def _not_found():
    return error(404, 'NOT_FOUND', '없는 글입니다.')


def _get_post(post_id):
    return Post.objects.select_related('user').filter(pk=post_id).first()


def _fresh(request, post_id):
    """저장 뒤 다시 읽어 응답한다. 그사이 지워졌으면 404 (500이 아니라, 2차 리뷰 C2-2)"""
    post = _get_post(post_id)
    return ok(post_data(request, post)) if post else _not_found()


class ReadAnyWriteMember(IsAuthenticated):
    """GET은 누구나, 그 밖(쓰기)은 로그인한 회원만"""

    def has_permission(self, request, view):
        return request.method == 'GET' or super().has_permission(request, view)


@api_view(['GET', 'POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([ReadAnyWriteMember])
def posts(request):
    if request.method == 'POST':
        s = PostSerializer(data=request.data)
        if not s.is_valid():
            return _bad(s.errors)
        v = s.validated_data
        post = Post.objects.create(user=request.user, board=v['board'], title=v['title'], content=v['content'],
                                   status='RECEIVED' if v['board'] == 'SUGGEST' else None)
        return ok(post_data(request, post), status=201)

    board = request.query_params.get('board')
    page = positive_int(request.query_params.get('page'), 1)
    size = positive_int(request.query_params.get('size'), 20, MAX_SIZE)
    if board not in dict(Post.BOARDS) or page is None or size is None:
        return error(400, 'INVALID_PARAMETER', '쿼리 값이 허용 범위를 벗어났습니다.')
    qs = Post.objects.filter(board=board)
    total = qs.count()
    start = (page - 1) * size
    meta = {'page': page, 'size': size, 'total': total}
    if start >= total:
        return ok([], meta)
    rows = (qs.select_related('user').annotate(comment_count=Count('comments'))
            .order_by('-created_at', '-id')[start:start + size])
    return ok([post_item(p) for p in rows], meta)


@api_view(['GET', 'PATCH', 'DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([ReadAnyWriteMember])
def post_detail(request, post_id):
    post = _get_post(post_id)
    if post is None:
        return _not_found()
    if request.method == 'GET':
        return ok(post_data(request, post))
    if request.method == 'DELETE':
        if not _can_delete(request, post):
            return _forbidden()
        post.delete()   # 댓글은 CASCADE로 함께 지워진다
        return Response(status=204)
    if not _is_mine(request, post):   # 수정은 글쓴이만 (관리자도 남의 글은 못 고친다)
        return _forbidden()
    s = PostEditSerializer(data=request.data, partial=True)
    if not s.is_valid():
        return _bad(s.errors)
    changed = {k: v for k, v in s.validated_data.items() if getattr(post, k) != v}
    if changed:
        # 제목·본문만 UPDATE 한다: 같은 때 관리자가 저장한 상태·답변을 덮어쓰지 않는다 (C-1).
        # 그 사이 글이 지워졌으면 0행 → 404
        now = timezone.now()
        if not Post.objects.filter(pk=post.pk).update(**changed, edited_at=now, updated_at=now):
            return _not_found()
    return _fresh(request, post.pk)


@api_view(['PATCH'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def post_answer(request, post_id):
    post = _get_post(post_id)
    if post is None:
        return _not_found()
    if not request.user.is_staff:
        return error(403, 'FORBIDDEN', '관리자만 처리 상태와 답변을 바꿀 수 있습니다.')
    if post.board != 'SUGGEST':
        return _bad({'board': ['건의사항 글에만 답변할 수 있습니다.']})
    s = AnswerSerializer(data=request.data)
    if not s.is_valid():
        return _bad(s.errors)
    v = s.validated_data
    now = timezone.now()
    changed = {}
    if 'status' in v and v['status'] != post.status:
        changed['status'] = v['status']
    if 'answer' in v:
        new = v['answer'].strip() or None
        if new != post.answer:
            changed.update(answer=new, answered_at=now if new else None)
    if changed:
        # 상태·답변만 UPDATE 한다: 같은 때 글쓴이가 고친 제목·본문을 덮어쓰지 않고, '수정됨'(edited_at)도 바꾸지 않는다 (C-1, C-3)
        if not Post.objects.filter(pk=post.pk).update(**changed, updated_at=now):
            return _not_found()
    return _fresh(request, post.pk)


@api_view(['POST'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def post_comments(request, post_id):
    post = _get_post(post_id)
    if post is None:
        return _not_found()
    s = CommentSerializer(data=request.data)
    if not s.is_valid():
        return _bad(s.errors)
    try:
        c = Comment.objects.create(post=post, user=request.user, content=s.validated_data['content'])
    except IntegrityError:   # 읽은 뒤 쓰기 전에 글이 지워졌다 (외래 키)
        return _not_found()
    return ok(comment_data(request, c), status=201)


@api_view(['DELETE'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def comment_detail(request, comment_id):
    c = Comment.objects.filter(pk=comment_id).first()
    if c is None:
        return error(404, 'NOT_FOUND', '없는 댓글입니다.')
    if not _can_delete(request, c):
        return _forbidden()
    c.delete()
    return Response(status=204)

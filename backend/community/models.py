from django.conf import settings
from django.db import models


# 커뮤니티 글 1건 (erd.md 3절, REQ-COM-001, 002, 004)
class Post(models.Model):
    BOARDS = [('FREE', '자유'), ('SUGGEST', '건의사항')]
    # 건의사항 처리 상태. 자유 글은 NULL
    STATUSES = [('RECEIVED', '접수'), ('REVIEWING', '검토 중'), ('DONE', '반영'), ('HOLD', '보류')]

    board = models.CharField(max_length=10, choices=BOARDS)
    # user: 글쓴이. 탈퇴하면 글도 지운다 (REQ-USR-004)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=100)
    content = models.TextField()   # 최대 5,000자는 API(시리얼라이저)가 막는다
    status = models.CharField(max_length=10, choices=STATUSES, null=True, blank=True)
    answer = models.TextField(null=True, blank=True)       # 관리자 답변 (건의사항만)
    answered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)   # UTC
    updated_at = models.DateTimeField(auto_now=True)       # 마지막으로 바뀐 시각 (답변·상태 포함)
    # edited_at: 글쓴이가 제목·본문을 실제로 바꾼 마지막 시각. NULL = 고친 적 없음 (화면의 '수정됨', Codex 리뷰 C-3)
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'community_post'
        indexes = [models.Index(fields=['board', 'created_at'], name='ix_community_post_board')]


# 댓글 1건 (REQ-COM-003). 수정은 없다
class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.CharField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'community_comment'
        indexes = [models.Index(fields=['post', 'created_at'], name='ix_community_comment_post')]

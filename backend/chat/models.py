"""채팅 대화 기록 (Y13, REQ-CHT-008, REQ-NFR-002·008). 회원 탈퇴 시 CASCADE로 함께 지운다."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models, transaction
from django.utils import timezone


class ChatSession(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='chat_sessions')
    title = models.CharField(max_length=100)          # 첫 질문 앞부분
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)   # 회원이 지운 시각. NULL = 지우지 않음

    class Meta:
        db_table = 'chat_session'
        indexes = [models.Index(fields=['user', 'created_at'], name='idx_chat_session_user')]

    def erase(self):
        """회원이 대화를 지운다: 글(제목·질문·답변·출처)은 비우고 행은 남긴다.

        행까지 지우면 오늘 질문 수(REQ-NFR-008)가 줄어 하루 한도가 되살아나고, LLM 비용 집계용 토큰 기록도 사라진다.
        반환: 지웠으면 True, 그사이 다른 요청이 이미 지웠으면 False (처음 지운 시각을 바꾸지 않는다).
        """
        with transaction.atomic():
            # 질문 저장(chat/views.py messages)·add_answer와 같은 행을 잠가 서로 겹치지 않게 한다
            locked = ChatSession.objects.select_for_update().filter(pk=self.pk, deleted_at=None).first()
            if locked is None:
                return False
            locked.title = ''
            locked.deleted_at = timezone.now()
            locked.save(update_fields=['title', 'deleted_at'])
            locked.messages.update(content='', sources=[])
            return True

    def discard(self):
        """답을 만들지 못했거나 LLM을 쓰지 않은 임시 대화를 행까지 지워 하루 한도를 돌려준다 (회원이 지우는 erase와 다르다).

        그냥 delete()하면 메시지 → 대화 순으로 잠가 회원 탈퇴와 교착이 난다. 탈퇴·질문 저장과 같은 회원 → 대화 순으로 잠근다.
        대화만 잠그면 모자라다: 탈퇴가 user_id 인덱스를 먼저 잠그고 있어 행을 지울 때 다시 엇갈린다.
        이미 없는 대화면 아무것도 하지 않는다.
        """
        with transaction.atomic():
            get_user_model().objects.select_for_update().filter(pk=self.user_id).first()
            locked = ChatSession.objects.select_for_update().filter(pk=self.pk).first()
            if locked is not None:
                locked.delete()

    def add_answer(self, content, sources, **fields):
        """답변을 저장한다. 답변을 만드는 사이 회원이 대화를 지웠으면 글 없이 토큰만 남긴다.
        회원이 탈퇴해 대화 행이 없어졌으면 아무것도 저장하지 않고 None."""
        with transaction.atomic():
            locked = ChatSession.objects.select_for_update().filter(pk=self.pk).first()
            if locked is None:
                return None
            if locked.deleted_at:
                content, sources = '', []
            return ChatMessage.objects.create(session=self, role='assistant', content=content, sources=sources, **fields)


class ChatMessage(models.Model):
    ROLE_CHOICES = [('user', '사용자'), ('assistant', '상담')]
    INTENT_CHOICES = [('판매', '판매'), ('시세', '시세'), ('병해충', '병해충'), ('날씨재해', '날씨재해'), ('재배', '재배'),
                      ('내농사', '내농사'), ('종합', '종합'), ('범위밖', '범위밖')]

    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name='messages')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    content = models.TextField()
    # 판단된 역할. 사용자 메시지는 비어 있다
    intent = models.CharField(max_length=10, choices=INTENT_CHOICES, null=True, blank=True)
    # 인용된 근거만 [{n, title, source_label, url, source_type}]
    sources = models.JSONField(default=list, blank=True)
    # 이 답변에 쓴 LLM 토큰 합계와 걸린 시간 (비용·응답 시간 측정, REQ-NFR-002·008)
    input_tokens = models.IntegerField(default=0)
    output_tokens = models.IntegerField(default=0)
    latency_ms = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'chat_message'
        indexes = [models.Index(fields=['session', 'created_at'], name='idx_chat_message_session')]

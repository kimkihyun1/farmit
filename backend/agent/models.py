from django.conf import settings
from django.db import models

from codes.models import Item


# 내 농사. 회원이 실제로 키우는 품목 하나 (erd.md 3절, REQ-AGT-001)
#   관심 품목(user_interest_item)은 가격을 보려는 품목이라 따로 둔다
class MyFarm(models.Model):
    STAGES = [('PREPARE', '준비 중'), ('GROWING', '재배 중'), ('SELLING', '판매 중')]

    # user: 회원 FK. 회원을 삭제하면 내 농사도 함께 삭제된다 (DB 컬럼은 user_id)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    # item: 품목 FK. 내 농사가 있는 품목은 지울 수 없게 막는다 (PROTECT, DB 컬럼은 item_id)
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    # stage: 회원이 고른 현재 단계. 판매 중 = 수확했거나 저장해 두고 팔 것이 있음
    stage = models.CharField(max_length=10, choices=STAGES, default='GROWING')
    # expected_volume_kg: 예상 수확량 또는 팔 물량 (kg). 모르면 NULL
    expected_volume_kg = models.DecimalField(max_digits=12, decimal_places=1, null=True, blank=True)
    # created_at, updated_at: UTC
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'my_farm'
        # 같은 회원이 같은 품목을 두 번 등록할 수 없다
        constraints = [models.UniqueConstraint(fields=['user', 'item'], name='uk_my_farm')]


# 내 농사 1건의 하루치 "오늘 할 일" 묶음 (erd.md 3절, REQ-AGT-003, 005)
class DailyBrief(models.Model):
    STATUSES = [('OK', '에이전트가 만듦'), ('FALLBACK', '도구 결과만으로 만듦')]
    TRIGGERS = [('DAILY', '아침 배치'), ('WARNING', '특보로 다시 만듦'), ('MANUAL', '회원이 홈에서 만듦')]

    # farm: 내 농사 FK. 내 농사를 지우면 함께 삭제된다 (DB 컬럼은 farm_id)
    farm = models.ForeignKey(MyFarm, on_delete=models.CASCADE)
    # brief_date: 어느 날의 할 일인지 (한국 날짜)
    brief_date = models.DateField()
    # status: OK = LLM 에이전트가 만듦, FALLBACK = LLM 호출 실패로 도구 결과만으로 만든 기본 할 일
    status = models.CharField(max_length=10, choices=STATUSES)
    # summary: 한 줄 요약. 새로 할 일이 없으면 그 안내 문장
    summary = models.CharField(max_length=300)
    # trigger: 무엇 때문에 만들었나
    trigger = models.CharField(max_length=10, choices=TRIGGERS)
    # model, input_tokens, output_tokens, tool_calls: 비용 집계용 (REQ-NFR-008). FALLBACK이면 빈 값·0
    model = models.CharField(max_length=50, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    tool_calls = models.PositiveSmallIntegerField(default=0)
    # created_at, updated_at: UTC
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'daily_brief'
        # 같은 내 농사의 같은 날은 한 행. 다시 만들면 이 행을 고쳐 쓴다 (멱등)
        constraints = [models.UniqueConstraint(fields=['farm', 'brief_date'], name='uk_daily_brief')]


# 할 일 1건 (erd.md 3절, REQ-AGT-003, 004)
class DailyTodo(models.Model):
    # brief: 하루치 묶음 FK. 묶음을 지우면 함께 삭제된다 (DB 컬럼은 brief_id)
    brief = models.ForeignKey(DailyBrief, on_delete=models.CASCADE, related_name='todos')
    # position: 보여 줄 순서 (1부터)
    position = models.PositiveSmallIntegerField()
    # title: 할 일
    title = models.CharField(max_length=100)
    # reason: 왜 오늘 해야 하는지
    reason = models.CharField(max_length=500)
    # sources: 이 할 일이 나온 근거 목록 [{title, source_label, url, source_type}]. 비어 있는 할 일은 저장하지 않는다
    sources = models.JSONField(default=list)
    # done_at: 체크한 시각 (UTC). 비어 있으면 안 끝냄
    done_at = models.DateTimeField(null=True, blank=True)
    # created_at: UTC
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'daily_todo'
        ordering = ['position', 'id']

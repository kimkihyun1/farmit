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
    STATES = [('OPEN', '아직'), ('DONE', '끝냄'), ('SKIPPED', '건너뜀'), ('POSTPONED', '내일로 미룸')]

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
    # done_at: 체크한 시각 (UTC). 비어 있으면 안 끝냄. state가 DONE일 때만 값이 있다
    done_at = models.DateTimeField(null=True, blank=True)
    # state: OPEN 아직 · DONE 끝냄 · SKIPPED 건너뜀(다시 넘기지 않음) · POSTPONED 회원이 내일로 미룸 (2026-12-21 추가)
    state = models.CharField(max_length=10, choices=STATES, default='OPEN')
    # carried_from: 이 할 일이 넘어온 전날 할 일. 한 할 일은 한 번만 넘어간다 (OneToOne → 다시 만들어도 두 번 넘기지 않는다)
    carried_from = models.OneToOneField('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='carried_to')
    # carry_count: 몇 번 넘어왔나. 0 = 오늘 새로 만든 일
    carry_count = models.PositiveSmallIntegerField(default=0)
    # plan_item: 이 할 일이 나온 주간 계획 항목. NULL = 계획 없이 그날 만든 일 (2026-12-21 추가)
    #   계획 항목이 있으면 window로 이월을 정한다 (farmlog.to_carry)
    plan_item = models.ForeignKey('PlanItem', on_delete=models.SET_NULL, null=True, blank=True, related_name='todos')
    # ref: 이 할 일이 나온 원본 자료 (2026-12-21, Codex 3차 리뷰). 제목은 보여 주기용이라 같은 일인지 판단에 쓰지 않는다.
    #   'alert:<special_event id>' 특보 대응 · 'sale:<품목 id>:<예측 기준 주>' / 'sale:<품목 id>:settle:<정산일>' 판매 추천 ·
    #   'schedule:<농작업 이름>' 농작업일정. LLM이 만든 일·계획 항목에서 온 일은 '' (LLM 실패 때의 기본 할 일만 채운다)
    ref = models.CharField(max_length=100, blank=True, default='')
    # valid_until: 원본 자료로 이 일을 할 수 있는 마지막 날 (한국 날짜). 있으면 이 날까지만 다음 날로 넘긴다.
    #   특보 = 발표일 + 6일, 판매 추천 = 마지막 대상 주의 일요일(예측) 또는 정산일 + 6일. NULL = 기존 규칙(제목 날짜·횟수)
    valid_until = models.DateField(null=True, blank=True)
    # created_at: UTC
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'daily_todo'
        ordering = ['position', 'id']
        indexes = [models.Index(fields=['ref'], name='idx_daily_todo_ref')]


# 농사 일지 1건: 한 일·건너뛴 일 (erd.md 3절, 2026-12-21 추가). 할 일 체크가 곧 일지 기록이다
class FarmLog(models.Model):
    RESULTS = [('DONE', '했음'), ('SKIPPED', '건너뜀')]
    SOURCES = [('AUTO', '할 일 체크'), ('USER', '회원이 직접 씀')]

    # farm: 내 농사 FK. 내 농사를 지우면 함께 삭제된다
    farm = models.ForeignKey(MyFarm, on_delete=models.CASCADE)
    # log_date: 한 날 (한국 날짜)
    log_date = models.DateField()
    # task_key: 작업 이름을 맞춘 값. 농작업일정의 작업 이름 → 작업 묶음(시비·전정 등) → '기타' 순으로 찾는다
    task_key = models.CharField(max_length=50)
    # text: 무엇을 했나 (할 일 제목)
    text = models.CharField(max_length=100)
    # result: 했음 / 건너뜀
    result = models.CharField(max_length=10, choices=RESULTS)
    # source: AUTO = 할 일 체크로 남김, USER = 회원이 직접 씀(아직 화면 없음)
    source = models.CharField(max_length=10, choices=SOURCES, default='AUTO')
    # todo: 이 기록을 만든 할 일. 체크를 취소하면 기록을 지운다. 할 일이 지워져도 기록은 남는다
    todo = models.OneToOneField(DailyTodo, on_delete=models.SET_NULL, null=True, blank=True, related_name='log')
    # created_at: UTC
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'farm_log'
        indexes = [models.Index(fields=['farm', 'log_date'], name='idx_farm_log_date')]


# 내 농사 1건의 한 주 계획 (erd.md 3절, 2026-12-21 추가, REQ-AGT-011). 그 주 첫 할 일을 만들 때 한 번 만든다
class WeeklyPlan(models.Model):
    STATUSES = [('OK', '에이전트가 만듦'), ('FALLBACK', '농작업일정·넘어온 일로 만듦')]

    # farm: 내 농사 FK. 내 농사를 지우면 함께 삭제된다
    farm = models.ForeignKey(MyFarm, on_delete=models.CASCADE)
    # week_start: 그 주 월요일 (한국 날짜)
    week_start = models.DateField()
    # summary: 이번 주를 한 문장으로
    summary = models.CharField(max_length=300)
    # status: OK = LLM 에이전트가 만듦, FALLBACK = LLM 실패로 농작업일정과 지난주 못 끝낸 일로 만듦
    status = models.CharField(max_length=10, choices=STATUSES)
    # model, input_tokens, output_tokens, tool_calls: 비용 집계용 (REQ-NFR-008). FALLBACK이면 빈 값·0
    model = models.CharField(max_length=50, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    tool_calls = models.PositiveSmallIntegerField(default=0)
    # created_at: UTC
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'weekly_plan'
        # 같은 내 농사의 같은 주는 한 행 (주 1회)
        constraints = [models.UniqueConstraint(fields=['farm', 'week_start'], name='uk_weekly_plan')]


# 주간 계획 항목 1건 (erd.md 3절, 2026-12-21 추가). 권장 시기(window)는 서버가 검증한 날짜만 저장한다
class PlanItem(models.Model):
    STATES = [('PLANNED', '할 예정'), ('DONE', '끝냄'), ('SKIPPED', '건너뜀'), ('CARRIED', '다음 주로 넘김')]

    # plan: 주간 계획 FK. 계획을 지우면 함께 삭제된다
    plan = models.ForeignKey(WeeklyPlan, on_delete=models.CASCADE, related_name='items')
    # position: 보여 줄 순서 (1부터)
    position = models.PositiveSmallIntegerField()
    # task_key: 작업 이름 (farmlog.task_key와 같은 규칙). 일지와 맞춰 볼 때 쓴다
    task_key = models.CharField(max_length=50)
    # title, reason: 할 일과 이유
    title = models.CharField(max_length=100)
    reason = models.CharField(max_length=500)
    # window_start, window_end: 권장 시기 (한국 날짜). 그 주 안, 계획을 만든 날 이후만 저장한다
    window_start = models.DateField()
    window_end = models.DateField()
    # sources: 근거 목록 [{title, source_label, url, source_type}]. 비어 있는 항목은 저장하지 않는다
    sources = models.JSONField(default=list)
    # state: PLANNED 할 예정 · DONE 끝냄 · SKIPPED 건너뜀 · CARRIED 권장 시기가 지나 다음 주 계획 후보로 넘김
    state = models.CharField(max_length=10, choices=STATES, default='PLANNED')
    # carried_count: 다음 주로 몇 번 넘어왔나. 0 = 이번 주에 처음 계획한 일
    carried_count = models.PositiveSmallIntegerField(default=0)
    # ref: 원본 자료 (daily_todo.ref와 같은 값, 2026-12-21 4차 리뷰). LLM 실패 때 농작업일정으로 만든 항목만 'schedule:<농작업 이름>'.
    #   오늘 할 일로 옮길 때 그대로 넘겨, 주간 계획과 오늘 할 일이 같은 농작업을 같은 일로 본다
    ref = models.CharField(max_length=100, blank=True, default='')

    class Meta:
        db_table = 'plan_item'
        ordering = ['position', 'id']

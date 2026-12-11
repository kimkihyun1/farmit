"""채팅 에이전트의 도구 묶음 (K67, REQ-AGT-009). LLM이 골라 부르는 읽기 전용 함수들이다.

도구 하나 = fn(ctx, 입력) → (역할, 근거 목록 또는 안내 글).
- 근거 모양은 채팅 근거와 같다: {'title', 'source_label', 'url', 'source_type', 'text'}. 번호(n)는 run()이 한 답변 안에서 이어 매긴다
- 자료가 없으면 빈 목록. 숫자는 모두 DB·계산값 그대로이고 LLM은 설명만 한다
- 품목·물량을 몰라 되물어야 하거나 예측·거래 기록이 없으면 ctx.ask()로 정해진 안내 문구를 남긴다.
  다른 도구도 근거를 못 찾았으면 service.run()이 LLM 답 대신 그 문구를 그대로 보낸다 (REQ-CHT-002)
- farm_schedule·weather·alerts는 오늘 할 일 에이전트의 도구(agent/tools.py)를 그대로 쓴다
"""
import math
from dataclasses import dataclass, field
from datetime import date

from agent.models import DailyBrief, MyFarm
from chat import price_context
from chat import prompts as P
from chat import sale_days
from chat import service as svc
from rag import crops as crop_util
from rag import retrieve

EVIDENCE_SIZE = 6
MAX_VOLUME_KG = 1_000_000_000
TOPICS = ('병해충', '날씨재해', '재배')
NO_FARM = '등록한 내 농사가 없습니다. 내 농사 화면에서 키우는 품목을 등록하면 매일 할 일을 정리해 드립니다.'
WEEKDAYS = '월화수목금토일'


@dataclass
class Context:
    """질문 1건을 처리하는 동안 도구들이 함께 보는 값과, 도구가 남기는 결과."""
    user: object
    question: str
    item: object            # 화면에서 고른 품목 (없으면 None)
    crop: str               # 고른 품목의 작물 이름 (없으면 None)
    known: set
    history: list
    today: date
    recommend: object       # prices의 판매 추천 계산 함수
    market: object          # 화면에서 보던 시장 (없으면 None)
    evidence: dict = field(default_factory=dict)    # 번호 → 근거. 한 답변 안에서 이어 매긴다
    intents: list = field(default_factory=list)     # 근거를 돌려준 도구의 역할
    tried: list = field(default_factory=list)       # 부른 도구의 역할 (근거가 없어도)
    used: list = field(default_factory=list)        # 근거를 돌려준 도구 이름
    direct: tuple = None                            # (역할, 정해진 안내 문구)
    recommendation: dict = None                     # done 이벤트에 넣을 판매 추천 요약
    queries: list = field(default_factory=list)     # 검색어 (원문 링크를 고를 때 쓴다)
    search: tuple = None                            # 첫 자료 검색의 (작물, 주제)
    seen_chunks: set = field(default_factory=set)

    def ask(self, intent, message):
        if self.direct is None:
            self.direct = (intent, message)
        return f'이 도구로는 답할 수 없다. 사용자에게 이렇게 안내한다: {message}'

    def intent(self):
        kinds = list(dict.fromkeys(self.intents))
        return kinds[0] if len(kinds) == 1 else '종합' if kinds else '범위밖'


def _crop(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _other_crop(ctx, crop):
    """품목을 골라 둔 화면(판매 추천)에서 다른 작물을 물으면 품목 변경 안내 (REQ-CHT-004). 품종 이름(홍로 → 사과)도 LLM이 잡는다."""
    if ctx.crop and crop and crop != ctx.crop and crop in ctx.known:
        return P.OTHER_CROP.format(crop=ctx.crop, other=crop, other_ro=P.josa(crop, '으로', '로'))
    return None


def search_docs(ctx, inp):
    topic = inp.get('topic') if inp.get('topic') in TOPICS else '재배'
    crop = _crop(inp.get('crop'))
    other = _other_crop(ctx, crop)
    if other:
        return topic, ctx.ask(topic, other)
    q_crop = ctx.crop or (crop if crop in ctx.known else None)
    # 품목을 고르지 않았고 질문에 작물이 둘 이상이면("사과와 배 중 …") 한 작물 자료로 좁히지 않고 전체에서 찾는다
    search_crop = q_crop if ctx.crop or len(crop_util.find_crops(ctx.question, ctx.known)) < 2 else None
    queries = [q for q in [inp.get('query')] if isinstance(q, str) and q.strip()]
    ctx.queries += queries
    if ctx.search is None:
        ctx.search = (q_crop, topic)
    found = retrieve.search(ctx.question, crop=search_crop, queries=queries, size=EVIDENCE_SIZE)
    fresh = [e for e in found if e.get('chunk_id') is None or e['chunk_id'] not in ctx.seen_chunks]   # 같은 자료를 두 번 싣지 않는다
    ctx.seen_chunks.update(e['chunk_id'] for e in fresh if e.get('chunk_id') is not None)
    return topic, fresh


def _volume(value):
    """LLM이 준 물량 → kg. 없거나 NaN·무한대·터무니없는 값이면 None (다시 묻는다)."""
    try:
        volume = float(value)
    except (TypeError, ValueError):
        return None
    return volume if math.isfinite(volume) and 0 < volume <= MAX_VOLUME_KG else None


def sale_recommendation(ctx, inp):
    crop = _crop(inp.get('crop'))
    other = _other_crop(ctx, crop)
    if other:
        return '판매', ctx.ask('판매', other)
    item = ctx.item or svc.find_item(crop)
    if item is None:
        return '판매', ctx.ask('판매', P.UNKNOWN_CROP.format(crop_eun=P.josa(crop, '은', '는')) if crop else P.ASK_CROP)
    volume = _volume(inp.get('volume_kg'))
    if volume is None:
        return '판매', ctx.ask('판매', P.ASK_VOLUME.format(crop_eul=P.josa(item.name, '을', '를')))
    try:
        desired = date.fromisoformat(str(inp['desired_date'])) if inp.get('desired_date') else None
    except ValueError:
        desired = None
    status, data, meta = ctx.recommend(ctx.user, item, volume, desired)
    if status != 200:
        return '판매', ctx.ask('판매', P.NO_FORECAST_YET.format(crop=item.name))
    results, notes, day_lines = data.get('results') or [], [], []
    if data['forecast_available']:
        results, note = svc._market_results(results, svc._question_market(ctx.question, ctx.history))
        notes = [note] if note else []
        # 날짜 추천: 예측은 주 단위라 1순위 시장의 요일 패턴으로 그 주 안의 날짜를 고른다
        if results:
            top = results[0]
            same = [r for r in results if r['market_id'] == top['market_id']]
            pattern = sale_days.weekday_pattern(item, top['market_id'], ctx.today)
            day_lines = sale_days.days_text(item, top['market_name'], pattern, sale_days.pick_days(same, pattern, ctx.today),
                                            svc._asks_date(ctx.question, ctx.history))
    text = '\n'.join([svc._sales_result_text(data, meta, results, notes)] + ([''] + day_lines if day_lines else []))
    ctx.recommendation = {'item_id': item.item_id, 'volume_kg': volume, 'top': results[:3]}
    return '판매', [{**{k: svc.SALES_SOURCE[k] for k in ('title', 'source_label', 'url', 'source_type')},
                    'text': f'{item.name} 판매 추천 계산 결과\n{text}'}]


def price_history(ctx, inp):
    crop = _crop(inp.get('crop'))
    other = _other_crop(ctx, crop)
    if other:
        return '시세', ctx.ask('시세', other)
    item = ctx.item or svc.find_item(crop)
    if item is None:
        return '시세', ctx.ask('시세', P.UNKNOWN_CROP.format(crop_eun=P.josa(crop, '은', '는')) if crop else P.ASK_PRICE_CROP)
    target = (price_context.parse_target(inp['date'], ctx.today, ctx.question) if inp.get('date') else None) \
        or price_context.default_target(ctx.today)
    found = price_context.build(item, target, ctx.question, ctx.today, ctx.market)
    if not found:
        return '시세', ctx.ask('시세', P.NO_PRICE_DATA.format(crop=item.name, week=price_context.monday(target).isoformat()))
    return '시세', found


def my_farms(user):
    return list(MyFarm.objects.filter(user=user).select_related('item').order_by('created_at', 'id')) if user else []


def my_todos(ctx, inp):
    """내 농사별 오늘 할 일. 저장된 것만 읽는다 (새로 만들지 않는다)."""
    farms = my_farms(ctx.user)
    if not farms:
        return '내농사', ctx.ask('내농사', NO_FARM)
    briefs = {b.farm_id: b for b in DailyBrief.objects.filter(farm__in=farms, brief_date=ctx.today).prefetch_related('todos')}
    day = f'{ctx.today.month}월 {ctx.today.day}일({WEEKDAYS[ctx.today.weekday()]})'
    out = []
    for farm in farms:
        brief = briefs.get(farm.id)
        if brief is None:
            lines = ['오늘 할 일이 아직 만들어지지 않았다. 홈 화면을 열면 만들어진다.']
        else:
            lines = [f'단계: {farm.get_stage_display()}', f'요약: {brief.summary}']
            for t in brief.todos.all():
                labels = ', '.join(dict.fromkeys(s['source_label'] for s in t.sources))
                lines.append(f"- {'끝냄' if t.done_at else '아직 안 함'}: {t.title} / 왜 오늘인지: {t.reason} / 나온 자료: {labels}")
            if len(lines) == 2:
                lines.append('- 오늘 새로 할 일은 없다.')
        out.append({'title': f'{farm.item.name} 오늘 할 일 ({day})', 'source_label': '팜잇 내 농사 도우미', 'url': '',
                    'source_type': 'daily_brief', 'text': '\n'.join(lines)})
    return '내농사', out


def farm_schedule(ctx, inp):
    from agent import tools as farm_tools   # agent.tools가 chat.service를 가져오므로 여기서 가져온다 (순환 방지)
    crop = _crop(inp.get('crop'))
    other = _other_crop(ctx, crop)
    if other:
        return '재배', ctx.ask('재배', other)
    item = ctx.item or svc.find_item(crop)
    return '재배', farm_tools.farm_schedule(MyFarm(user=ctx.user, item=item), ctx.today) if item else []


def weather(ctx, inp):
    from agent import tools as farm_tools
    return '날씨재해', farm_tools.weather(MyFarm(user=ctx.user), ctx.today) if ctx.user else []


def alerts(ctx, inp):
    """내 지역 알림 + 내 농사 품목의 알림. 내 농사가 없으면 품목과 상관없는 알림만."""
    from agent import tools as farm_tools
    if not ctx.user:
        return '날씨재해', []
    out = {}
    for farm in my_farms(ctx.user) or [MyFarm(user=ctx.user)]:
        for e in farm_tools.alerts(farm, ctx.today):
            out.setdefault((e['title'], e['text']), e)
    return '날씨재해', list(out.values())


_CROP = {'type': 'string', 'description': '작물 이름 (예: 사과). 품종 이름이면 작물 이름으로 (홍로 → 사과)'}


def _schema(props=None, required=()):
    return {'type': 'object', 'properties': props or {}, 'required': list(required), 'additionalProperties': False}


# 도구 이름 → (LLM에 보여 줄 설명, 입력 모양, 함수, 진행 상태 단계, 진행 상태 문구)
TOOLS = {
    'search_docs': (
        '농촌진흥청 재배·병해충·재해 대응 자료에서 찾는다. 재배 방법, 병해충 증상·방제, 기상재해 대비·피해 대응, 농업 용어의 뜻.',
        _schema({'query': {'type': 'string', 'description': '검색용 짧은 명사구 (예: "사과 탄저병", "배 개화기 저온 피해")'},
                 'crop': _CROP, 'topic': {'type': 'string', 'enum': list(TOPICS)}}, ('query', 'topic')),
        search_docs, 'search', '농촌진흥청 자료를 찾는 중'),
    'sale_recommendation': (
        '어느 시장에 어느 주·며칠에 팔면 손에 남는 돈이 많은지 계산한다 (앞으로의 가격 예측 포함). '
        '판매 질문이면 품목이나 물량을 몰라도 부른다. 모르는 값은 비워 둔다.',
        _schema({'crop': _CROP,
                 'volume_kg': {'type': 'number', 'description': '팔 물량(kg). "1톤"은 1000. 질문과 이전 대화에 없거나 '
                                                               '"20상자"처럼 kg으로 바꿀 수 없으면 비운다'},
                 'desired_date': {'type': 'string', 'description': '원하는 판매 날짜 YYYY-MM-DD. "다음 주"는 그 주 월요일. 없으면 비운다'}}),
        sale_recommendation, 'recommend', '시장별 손에 남는 돈을 계산하는 중'),
    'price_history': (
        '이미 지난 가격이 왜 오르거나 내렸는지 볼 자료: 그 주 앞뒤 가격·물량, 1년 전, 명절, 주산지 사건, 생산량.',
        _schema({'crop': _CROP,
                 'date': {'type': 'string', 'description': '물은 지난 날짜 YYYY-MM-DD. 연도가 없으면 올해. "지난주"·"요즘"이면 비운다'}}),
        price_history, 'price', '그 무렵 가격·물량·날씨 기록을 살펴보는 중'),
    'my_todos': ('이 사람의 내 농사별 오늘 할 일과 그 이유, 끝냈는지 여부.', _schema(), my_todos, 'farm', '내 농사와 오늘 할 일을 살펴보는 중'),
    'farm_schedule': ('작물의 농작업일정에서 지금 하는 작업과 곧 시작할 작업.', _schema({'crop': _CROP}), farm_schedule,
                      'farm', '농작업일정을 살펴보는 중'),
    'weather': ('이 사람 지역의 현재 날씨와 오늘부터 3일 예보.', _schema(), weather, 'weather', '내 지역 날씨를 살펴보는 중'),
    'alerts': ('최근 7일 안에 이 사람 지역·품목에 나온 기상특보·병해충·수입 알림과 대응 요령.', _schema(), alerts,
               'weather', '최근 알림을 살펴보는 중'),
}


def defs():
    return [{'name': name, 'description': t[0], 'input_schema': t[1]} for name, t in TOOLS.items()]


def status(name):
    """도구 이름 → SSE status 이벤트의 data. 모르는 이름이면 None."""
    t = TOOLS.get(name)
    return {'step': t[3], 'message': t[4]} if t else None


def run(ctx, name, inp):
    """도구 하나를 실행하고 LLM에 돌려줄 글을 만든다. 근거에는 지금까지의 번호에 이어 번호를 붙인다."""
    intent, out = TOOLS[name][2](ctx, inp if isinstance(inp, dict) else {})
    ctx.tried.append(intent)
    if isinstance(out, str):
        return out
    found = [{**e, 'n': len(ctx.evidence) + i} for i, e in enumerate(out, 1)]
    if not found:
        return '자료 없음'
    ctx.evidence.update({e['n']: e for e in found})
    ctx.intents.append(intent)
    ctx.used.append(name)
    return retrieve.format_evidence(found)

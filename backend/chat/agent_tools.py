"""채팅 에이전트의 도구 묶음 (K67, REQ-AGT-009). LLM이 골라 부르는 읽기 전용 함수들이다.

도구 하나 = fn(ctx, 입력) → (역할, 근거 목록 또는 안내 글).
- 근거 모양은 채팅 근거와 같다: {'title', 'source_label', 'url', 'source_type', 'text'}. 번호(n)는 run()이 한 답변 안에서 이어 매긴다
- 자료가 없으면 빈 목록. 숫자는 모두 DB·계산값 그대로이고 LLM은 설명만 한다
- 품목·물량을 몰라 되물어야 하거나 예측·거래 기록이 없으면 ctx.ask()로 정해진 안내 문구를 남긴다.
  다른 도구도 근거를 못 찾았으면 service.run()이 LLM 답 대신 그 문구를 그대로 보낸다 (REQ-CHT-002)
- farm_schedule·weather·alerts는 오늘 할 일 에이전트의 도구(agent/tools.py)를 그대로 쓴다
"""
import math
import re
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
    called: list = field(default_factory=list)      # 시도한 도구 이름 (빈 결과·실패도). 캐시에 저장해도 되는 답인지 볼 때 쓴다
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


VOLUME_RE = re.compile(r'(\d[\d,.]*)\s*(kg|㎏|킬로그램|킬로|키로|톤|t)(?![A-Za-z])', re.I)
NUMBER_RE = re.compile(r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?')     # 쉼표는 천 단위 자리에만 ("1,200.5"). "1,5"는 숫자로 읽지 않는다
# 무게 바로 뒤에 오면 팔 물량이 아니라 포장 하나의 무게·차량 크기·단가 기준이다: "10kg짜리 30상자", "2톤 트럭", "1kg당"
NOT_TOTAL_RE = re.compile(r'\s*(짜리|들이|씩|당(?!장)|상자|박스|포대|자루|트럭|화물|차량|탑차|용달)')
PACK_COUNT_RE = re.compile(r'\d\s*(상자|박스|포대|자루)')            # "30상자": 물량을 말했지만 kg을 알 수 없다


def _read_volumes(text):
    """글에 적힌 팔 물량 → (kg 목록, 물량을 말했지만 전체 무게를 알 수 없는지).
    "500kg", "1,200 kg", "1.5톤"만 읽는다. 상자 수를 곱하는 계산은 하지 않는다 (모르면 되묻는다)."""
    volumes, vague = [], bool(PACK_COUNT_RE.search(text))
    for m in VOLUME_RE.finditer(text):
        number, unit = m.groups()
        if not NUMBER_RE.fullmatch(number):   # 잘못 적은 숫자의 일부만 읽지 않는다 ("1,5톤"을 5톤으로)
            return [], True
        if NOT_TOTAL_RE.match(text, m.end()):
            vague = True
            continue
        volume = _volume(float(number.replace(',', '')) * (1000 if unit.lower() in ('톤', 't') else 1))
        if volume is not None and volume not in volumes:
            volumes.append(volume)
    return volumes, vague and not volumes


def said_volumes(text):
    """글에 적힌 팔 물량들 → kg 목록."""
    return _read_volumes(text)[0]


def _sale_volume(ctx, item, llm_volume):
    """판매 추천에 쓸 물량 → (kg, 내 농사 등록 물량인지, 전체 무게를 되물어야 하는지). 없으면 kg이 None → 되묻는다 (REQ-CHT-002).

    순서: ① 이번 질문에 사용자가 적은 물량 → ② 이전 사용자 질문에 적힌 물량 → ③ 이 회원의 이 품목 내 농사에 등록한 물량.
    LLM이 준 값은 사용자 말에 실제로 있는 값일 때만 쓴다 (지어낸 값·상담 안내문의 예시 "500kg"을 믿지 않는다).
    ① 물량을 말했는데 전체 무게를 알 수 없거나("10kg짜리 30상자"), 여럿인데 LLM이 그중 하나를 고르지 못했으면
       첫 값이나 등록 물량으로 대신하지 않고 되묻는다.
    ② LLM이 그 값을 골라 넣었을 때만 쓴다: 앞 대화가 이 판매 상담과 이어지는지는 LLM이 본다.
       다른 품목만 말한 질문("배 700kg 얼마야?")의 물량은 LLM이 골라도 쓰지 않는다.
    """
    texts = svc._user_texts(ctx.question, ctx.history)
    now, vague = _read_volumes(texts[0])
    if vague or (len(now) > 1 and llm_volume not in now):
        return None, False, True
    if now:
        return (llm_volume if llm_volume in now else now[0]), False, False
    crop = crop_util.crop_name(item.name)
    for text in texts[1:]:
        named = crop_util.find_crops(text, ctx.known)
        if llm_volume in said_volumes(text) and (not named or crop in named):
            return llm_volume, False, False
    farm = MyFarm.objects.filter(user=ctx.user, item=item, expected_volume_kg__isnull=False).first() if ctx.user else None
    volume = _volume(farm.expected_volume_kg) if farm else None
    return volume, volume is not None, False


def sale_recommendation(ctx, inp):
    crop = _crop(inp.get('crop'))
    other = _other_crop(ctx, crop)
    if other:
        return '판매', ctx.ask('판매', other)
    item = ctx.item or svc.find_item(crop)
    if item is None:
        return '판매', ctx.ask('판매', P.UNKNOWN_CROP.format(crop_eun=P.josa(crop, '은', '는')) if crop else P.ASK_CROP)
    volume, registered, unclear = _sale_volume(ctx, item, _volume(inp.get('volume_kg')))
    if volume is None:
        return '판매', ctx.ask('판매', (P.ASK_TOTAL_VOLUME if unclear else P.ASK_VOLUME).format(crop_eul=P.josa(item.name, '을', '를')))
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
        if registered:   # 실제 호출에서 등록 물량으로 계산하고도 "물량을 알려 주시면"이라고 덧붙였다 (2026-12-13)
            notes.append('물량은 이 사람이 내 농사에 등록한 값이다. 물량을 다시 묻거나 알려 달라고 하지 않는다.')
        # 날짜 추천: 예측은 주 단위라 1순위 시장의 요일 패턴으로 그 주 안의 날짜를 고른다
        if results:
            top = results[0]
            same = [r for r in results if r['market_id'] == top['market_id']]
            pattern = sale_days.weekday_pattern(item, top['market_id'], ctx.today)
            day_lines = sale_days.days_text(item, top['market_name'], pattern, sale_days.pick_days(same, pattern, ctx.today),
                                            svc._asks_date(ctx.question, ctx.history))
    text = '\n'.join([svc._sales_result_text(data, meta, results, notes)] + ([''] + day_lines if day_lines else []))
    ctx.recommendation = {'item_id': item.item_id, 'volume_kg': volume, 'top': results[:3]}
    # 등록 물량으로 추천을 계산했을 때만 안내 문장을 근거에 달아 둔다. 답이 이 근거를 인용하면 service.run()이 답 끝에 붙인다
    # (예측이 없어 시장별 평균 가격만 준 경우에는 물량으로 계산한 것이 없다)
    note = {'volume_note': P.REGISTERED_VOLUME.format(crop=item.name, volume=f'{volume:,.10g}')} \
        if registered and data['forecast_available'] else {}
    return '판매', [{**{k: svc.SALES_SOURCE[k] for k in ('title', 'source_label', 'url', 'source_type')},
                    'text': f'{item.name} 판매 추천 계산 결과\n{text}', **note}]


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
    """내 농사별 오늘 할 일. 저장된 것만 읽는다 (새로 만들지 않는다).

    기본은 아직 안 한 일만 준다: 끝낸 일을 LLM이 다시 하라고 추천하지 않게 서버에서 뺀다. include_done이면 끝낸 일도 준다.
    요약(brief.summary)은 끝낸 일이 하나도 없을 때만 준다. 아침에 만든 글이라 끝낸 일이 그대로 적혀 있다."""
    farms = my_farms(ctx.user)
    if not farms:
        return '내농사', ctx.ask('내농사', NO_FARM)
    include_done = inp.get('include_done') is True
    briefs = {b.farm_id: b for b in DailyBrief.objects.filter(farm__in=farms, brief_date=ctx.today).prefetch_related('todos')}
    day = f'{ctx.today.month}월 {ctx.today.day}일({WEEKDAYS[ctx.today.weekday()]})'
    out = []
    for farm in farms:
        brief = briefs.get(farm.id)
        if brief is None:
            lines = ['오늘 할 일이 아직 만들어지지 않았다. 홈 화면을 열면 만들어진다.']
        else:
            todos = list(brief.todos.all())
            done = sum(1 for t in todos if t.done_at)
            lines = [f'단계: {farm.get_stage_display()}'] + ([] if done else [f'요약: {brief.summary}'])
            for t in todos:
                if t.done_at and not include_done:
                    continue
                if t.state in ('SKIPPED', 'POSTPONED'):     # 회원이 건너뛰거나 내일로 미룬 일은 오늘 권하지 않는다
                    lines.append(f"- {t.get_state_display()}: {t.title} (오늘 하라고 하지 않는다)")
                    continue
                labels = ', '.join(dict.fromkeys(s['source_label'] for s in t.sources))
                lines.append(f"- {'끝냄' if t.done_at else '아직 안 함'}: {t.title} / 왜 오늘인지: {t.reason} / 나온 자료: {labels}")
            if not todos:
                lines.append('- 오늘 새로 할 일은 없다.')
            elif done == len(todos):
                lines.append(f'- 오늘 할 일을 모두 끝냈다. 남은 할 일이 없다. (끝낸 일 {done}건)')
            elif done and not include_done:
                lines.append(f'(끝낸 일 {done}건은 뺐다. 끝낸 일을 다시 하라고 하지 않는다)')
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
    if item is None:
        return '재배', []
    farm, task = MyFarm(user=ctx.user, item=item), _crop(inp.get('task'))
    # 작업 이름을 물으면 전체 일정에서 찾는다 (가까운 3건에 없는 작업도). 아니면 오늘 할 일 에이전트와 같은 "지금·곧" 요약
    return '재배', farm_tools.task_schedule(farm, ctx.today, task) if task else farm_tools.farm_schedule(farm, ctx.today)


def weather(ctx, inp):
    from agent import tools as farm_tools
    found = farm_tools.weather(MyFarm(user=ctx.user), ctx.today) if ctx.user else []
    # 예보가 없는 날의 날씨를 LLM이 짐작해 쓰지 않게 근거에 범위를 적는다
    return '날씨재해', [{**e, 'text': e['text'] + '\n예보는 위에 적힌 날까지만 있다. 그 뒤 날씨는 알 수 없다.'} for e in found]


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
        '판매 질문이면 품목이나 물량을 몰라도 부른다. 모르는 값은 비워 둔다 (물량을 비우면 서버가 내 농사에 등록한 물량을 찾는다).',
        _schema({'crop': _CROP,
                 'volume_kg': {'type': 'number', 'description': '사용자가 말한 팔 물량(kg). "1톤"은 1000. 사용자가 질문과 이전 대화에서 '
                                                               '말하지 않았거나 "20상자"처럼 kg으로 바꿀 수 없으면 비운다'},
                 'desired_date': {'type': 'string', 'description': '원하는 판매 날짜 YYYY-MM-DD. "다음 주"는 그 주 월요일. 없으면 비운다'}}),
        sale_recommendation, 'recommend', '시장별 손에 남는 돈을 계산하는 중'),
    'price_history': (
        '이미 지난 가격이 왜 오르거나 내렸는지 볼 자료: 그 주 앞뒤 가격·물량, 1년 전, 명절, 주산지 사건, 생산량.',
        _schema({'crop': _CROP,
                 'date': {'type': 'string', 'description': '물은 지난 날짜 YYYY-MM-DD. 연도가 없으면 올해. "지난주"·"요즘"이면 비운다'}}),
        price_history, 'price', '그 무렵 가격·물량·날씨 기록을 살펴보는 중'),
    'my_todos': (
        '이 사람의 내 농사별 오늘 할 일과 그 이유. 기본은 아직 안 한 일만 돌려준다.',
        _schema({'include_done': {'type': 'boolean', 'description': '끝낸 일도 받으려면 true. 끝낸 일을 묻거나, 특정 할 일을 왜 해야 '
                                                                    '하는지 물을 때만 쓴다. "오늘 뭐 해야 해?"에는 쓰지 않는다'}}),
        my_todos, 'farm', '내 농사와 오늘 할 일을 살펴보는 중'),
    'farm_schedule': (
        '작물의 농작업일정. task를 비우면 지금 하는 작업과 곧 시작할 작업, task를 넣으면 1년 전체 일정에서 그 작업의 시기.',
        _schema({'crop': _CROP,
                 'task': {'type': 'string', 'description': '시기를 물은 농작업 이름 하나 (예: "열매솎기", "전정"). '
                                                           '특정 작업을 언제 하는지 물을 때만 넣는다'}}),
        farm_schedule, 'farm', '농작업일정을 살펴보는 중'),
    'weather': ('이 사람 지역의 현재 날씨와 오늘부터 3일 예보. 그 뒤 날씨는 없다.', _schema(), weather, 'weather', '내 지역 날씨를 살펴보는 중'),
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
    ctx.called.append(name)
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

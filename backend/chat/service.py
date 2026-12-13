"""채팅 답변 흐름 (Y13 → K67에서 도구 호출 에이전트로 바꿈, REQ-CHT-001~005, REQ-AGT-009).

질문 1건: 다른 품목·범위 밖 규칙 검사(LLM 없음) → 같은 질문 캐시 → 에이전트(rag.llm.stream_tools):
  LLM이 도구(chat/agent_tools.py: 자료 검색·판매 추천·지난 가격·오늘 할 일·농작업일정·날씨·알림)를 골라 부르고,
  도구가 돌려준 근거(한 답변 안에서 번호를 이어 매긴다)만으로 답을 스트리밍한다.
  - 품목·물량을 되물어야 하거나 예측·거래 기록이 없고 다른 근거도 없으면 → 정해진 안내 문구 (답변 LLM 없음)
  - 도구를 하나도 부르지 않았으면 → 범위 밖 안내. 도구를 불렀지만 근거가 없으면 → "자료에서 확인되지 않습니다"
  - 역할(intent)은 근거를 돌려준 도구로 정한다. 둘 이상이면 '종합'
사진이 있으면(REQ-CHT-010) 위 흐름 대신 _photo(): 사진 판독(LLM 1번) → 아는 작물이면 RAG 답변, 아니면 사진만 보고 답변.
→ 줄마다 약제 사용량 치환·근거 목록에 없는 번호 제거 → 인용된 근거만 출처로 → 면책 문구.

run()은 (이벤트 이름, dict)를 차례로 내는 제너레이터다. 뷰가 SSE로 바꿔 보낸다. DB 저장은 뷰가 한다.
"""
import hashlib
import logging
import re
from dataclasses import dataclass, field

from django.core.cache import cache

from chat import agent_tools as T
from chat import price_context
from chat import prompts as P
from codes.models import Item
from rag import crops as crop_util
from rag import guide_links as guide
from rag import llm, retrieve
from rag.dose_filter import SENT_SPLIT_RE, is_dose, mask_sentence
from rag.store import StoreUnavailable

logger = logging.getLogger(__name__)

CITE_RE = re.compile(r'\[근거[ \t]*(\d+(?:[ \t]*[,·][ \t]*\d+)*)\]')   # 줄이 바뀐 "[근거\n1]"은 인용이 아니다 (화면이 번호로 그리지 못한다)
HANGUL_RE = re.compile(r'[가-힣]')
LATIN_RE = re.compile(r'[A-Za-z]')
ENGLISH_LINE_LETTERS = 20   # 한글 없이 영문자가 이만큼 있는 줄은 영어로 쓴 생각 과정으로 본다
HISTORY_TURNS = 4            # 에이전트에 넣는 이전 메시지 수
EVIDENCE_SIZE = 6
MAX_TOOL_ROUNDS = 4          # 질문 1건에서 도구를 부르는 LLM 응답 수의 상한 (비용)
ANSWER_CACHE_SECONDS = 60 * 60 * 24
SALES_SOURCE = {'n': 1, 'title': '팜잇 판매 추천 계산', 'source_label': '팜잇 (aT 정산가격·주간 가격 예측)',
                'url': '', 'source_type': 'recommendation'}

# LLM 없이 범위 밖으로 보는 말 (REQ-CHT-004). 농업 질문과 겹치지 않는 주제만 둔다
OUT_OF_SCOPE_WORDS = ['보조금', '지원금', '지원사업', '대출', '융자', '보험금', '주식', '코인', '비트코인', '로또',
                      '레시피', '요리법', '맛집', '연애', '정치', '선거', '게임', '영화']
# '날씨 예보'·'세금'은 넣지 않는다: "날씨 예보에 서리가 온다는데"(날씨재해), "세금 떼면 얼마 남아요"(판매) 같은 질문을 막는다


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    calls: list = field(default_factory=list)

    def add(self, result):
        # 입력 토큰은 캐시에서 읽거나 쓴 것까지 합친다 (프롬프트 전체 크기. 비용은 calls의 cache_read로 따로 볼 수 있다)
        self.input_tokens += result.input_tokens + result.cache_read_tokens + result.cache_write_tokens
        self.output_tokens += result.output_tokens
        self.latency_ms += result.latency_ms
        self.calls.append({'model': result.model, 'in': result.input_tokens, 'out': result.output_tokens,
                           'cache_read': result.cache_read_tokens, 'ms': result.latency_ms})


def known_crop_names():
    return crop_util.crop_names_for_items(Item.objects.all())


def rule_check(question, crop, known):
    """LLM 없이 바로 안내할 질문이면 안내 문구, 아니면 None."""
    found = crop_util.find_crops(question, known)
    if crop and found and crop not in found:
        return P.OTHER_CROP.format(crop=crop, other=found[0], other_ro=P.josa(found[0], '으로', '로'))
    if any(w in question for w in OUT_OF_SCOPE_WORDS):
        return P.OUT_OF_SCOPE
    return None


def history_text(history):
    lines = []
    for m in history[-HISTORY_TURNS:]:
        who = '사용자' if m['role'] == 'user' else '상담'
        lines.append(f"{who}: {m['content'][:300]}")
    return '\n'.join(lines) or '(없음)'


class LineFilter:
    """스트리밍 글자를 줄 단위로 모아 안전 처리한 뒤 내보낸다.

    - 약제 사용량 → "[사용량: 등록 기준 확인]" (REQ-CHT-005). 처리 전 숫자가 화면에 잠깐도 나오지 않게 줄이 끝나야 내보낸다
    - [근거 n]에서 근거 목록에 없는 번호를 지운다 (REQ-CHT-003)
    - 한글이 없는 영어 문장 줄은 버린다 (모델이 생각 과정을 영어로 흘릴 때가 있다, K67)
    """

    def __init__(self, valid_numbers):
        self.valid = set(valid_numbers)
        self.buf = ''
        self.parent = ''
        self.out = []
        self.dropped = False    # 바로 앞 줄을 버렸다 → 이어지는 빈 줄도 버린다

    def _fix_cites(self, line):
        def rep(m):
            nums = [int(n) for n in re.split(r'\s*[,·]\s*', m.group(1))]
            keep = [n for n in dict.fromkeys(nums) if n in self.valid]
            return ''.join(f'[근거 {n}]' for n in keep)
        return CITE_RE.sub(rep, line)

    def _line(self, line):
        """줄 하나를 처리해 돌려준다. 버리는 줄이면 None."""
        english = not HANGUL_RE.search(line) and len(LATIN_RE.findall(line)) >= ENGLISH_LINE_LETTERS
        if english or (self.dropped and not line.strip()):
            self.dropped = True
            return None
        self.dropped = False
        # 문장마다 앞 문장(같은 줄의 앞 문장, 없으면 앞 줄)을 문맥으로 본다.
        # "만코제브 수화제를 쓰세요. 500배로 타서 뿌립니다."의 둘째 문장도 약제 문맥으로 잡으려고
        parts = SENT_SPLIT_RE.split(line)
        out = []
        for i, part in enumerate(parts):
            if i % 2 == 0 and part.strip():
                masked = is_dose(part, self.parent)
                if masked:
                    part = mask_sentence(part)
                # 치환한 문장은 약제 문맥이 이어지는 것으로 본다 ("500배로 타서 뿌립니다." 다음 "물 20L당 20g")
                self.parent = '약제 ' + part if masked else part
            out.append(part)
        line = self._fix_cites(''.join(out))
        self.out.append(line)
        return line

    def feed(self, text):
        self.buf += text
        lines = []
        while '\n' in self.buf:
            line, self.buf = self.buf.split('\n', 1)
            line = self._line(line)
            if line is not None:
                lines.append(line + '\n')
        return ''.join(lines)

    def flush(self):
        if not self.buf:
            return ''
        line, self.buf = self.buf, ''
        return self._line(line) or ''

    def text(self):
        return '\n'.join(self.out).strip()


def cited(answer, evidence):
    nums = []
    for m in CITE_RE.finditer(answer):
        for n in re.split(r'\s*[,·]\s*', m.group(1)):
            if int(n) not in nums:
                nums.append(int(n))
    by_n = {e['n']: e for e in evidence}
    return [{'n': n, 'title': by_n[n]['title'], 'source_label': by_n[n]['source_label'],
             'url': by_n[n].get('url', ''), 'source_type': by_n[n].get('source_type', '')}
            for n in sorted(nums) if n in by_n]


def answer_cache_key(today, crop, farms, question):
    """같은 질문 캐시의 열쇠. LLM에 들어가는 값(오늘·선택 품목·내 농사 목록·질문)을 모두 넣는다.
    → 내 농사가 다른 회원, 다른 날짜와는 답을 나누지 않는다. v2: 작물·질문만 넣던 옛 열쇠의 답을 다시 쓰지 않는다"""
    norm = re.sub(r'\s+', ' ', question).strip()
    return 'chat:answer:v2:' + hashlib.sha256(f'{today.isoformat()}|{crop}|{farms}|{norm}'.encode()).hexdigest()


def _stream_answer(system, user_content, evidence, usage, max_tokens=1500):
    """LLM 답변을 줄 단위로 안전 처리하며 delta 이벤트로 낸다. 반환은 마지막에 ('answer', 최종 본문)."""
    f = LineFilter([e['n'] for e in evidence])
    for kind, value in llm.stream(system, [{'role': 'user', 'content': user_content}], max_tokens=max_tokens):
        if kind == 'delta':
            out = f.feed(value)
            if out:
                yield 'delta', {'text': out}
        else:
            usage.add(value)
    tail = f.flush()
    if tail:
        yield 'delta', {'text': tail}
    yield 'answer', {'text': f.text()}


def _final(text, evidence, disclaimer=True):
    body = text.strip()
    if disclaimer:
        body = f'{body}\n\n{P.DISCLAIMER}'
    return body, cited(text, evidence)


def _market_results(results, market):
    """질문에 시장이 있으면 그 시장 행만 남기고 순위를 다시 매긴다. 그 시장 예측이 없으면 (전체, 안내 문장)."""
    if market is None:
        return results, None
    rows = [r for r in results if r['market_id'] == market.market_id]
    if not rows:
        return results, f'{market.name} 시장은 가격 예측 대상 시장이 아니라 전체 시장 순위를 보여 드립니다.'
    return [{**r, 'rank': i} for i, r in enumerate(rows, 1)], f'{market.name} 시장 결과만 보여 드립니다.'


def _user_texts(question, history):
    """이번 질문 → 이전 사용자 질문(최근 것부터). "정읍에서 며칠에 팔까?" 다음 "100kg"처럼 앞 질문의 조건을 이어 쓴다."""
    return [question] + [m['content'] for m in reversed(history[-HISTORY_TURNS:]) if m['role'] == 'user']


def _question_market(question, history):
    for text in _user_texts(question, history):
        m = price_context.find_market(text)
        if m:
            return m
    return None


DATE_ASK_RE = re.compile(r'며칠|몇\s*일|날짜|무슨\s*요일|어느\s*요일')


def _asks_date(question, history):
    return any(DATE_ASK_RE.search(t) for t in _user_texts(question, history))


def _sales_result_text(data, meta, results=None, notes=()):
    """추천 계산 응답 → LLM에 줄 짧은 표 (상위 5개). 숫자는 계산 결과 그대로.
    results: 시장으로 거른 행 (없으면 전체), notes: 표 앞에 붙일 안내 줄."""
    if not data['forecast_available']:
        rows = data.get('market_comparison') or []
        lines = [f"예측 대상이 아닌 품목이라 최근 정산일({meta.get('date')}) 시장별 평균 가격만 있습니다."]
        lines += [f"- {r.get('market_name')}: {r.get('avg_price')}원/kg" for r in rows[:5]]
        return '\n'.join(lines)
    results = data['results'] if results is None else results
    lines = list(notes) + [f"물량 {meta['volume_kg']}kg, 예측 기준 주 {meta['base_week']}, "
                           f"운송비 반영 {'예' if meta['costs']['transport_applied'] else '아니오(내 위치 미입력)'}"]
    rows = results[:5]
    wanted = next((r for r in results if r.get('is_desired')), None)
    if wanted and wanted not in rows:
        rows = rows + [wanted]  # 원하는 주의 가장 좋은 행은 순위가 낮아도 넣는다
    for r in rows:
        extra = []
        if r.get('is_desired'):
            extra.append('농가가 원한 판매 주')
        if r['is_closed']:
            extra.append(f"휴장일 {', '.join(r['closed_dates'])}")
        if r['holiday_notice']:
            extra.append(r['holiday_notice'])
        lines.append(
            f"{r['rank']}순위: {r['market_name']}, {r['target_week']} 주, 예측가 {r['pred_price']:,.0f}원/kg "
            f"(80% 범위 {r['lower80']:,.0f}~{r['upper80']:,.0f}), 손에 남는 돈 {r['net_won']:,}원 "
            f"(범위 {r['net_low_won']:,}~{r['net_high_won']:,}원), 운송비 {r['transport_won']:,}원, "
            f"보관비 {r['storage_won']:,}원" + (f" / 주의: {'; '.join(extra)}" if extra else ''))
    return '\n'.join(lines)


def find_item(crop):
    """작물 이름 → 가격 품목(Item). 이름이 같은 품목, 없으면 작물 이름이 같은 첫 품목."""
    if not crop:
        return None
    item = Item.objects.filter(name=crop).first()
    if item:
        return item
    for it in Item.objects.order_by('item_id'):
        if crop_util.crop_name(it.name) == crop:
            return it
    return None


def _photo(question, image, crop, known, usage, done, history):
    """사진이 있는 질문 (REQ-CHT-010). image: {'media_type', 'data'(base64)}. 사진은 LLM에만 넘기고 저장하지 않는다."""
    block = llm.image_block(image['media_type'], image['data'])
    yield 'status', {'step': 'photo', 'message': '사진을 살펴보는 중'}
    data, results = llm.complete_json(P.PHOTO_SYSTEM, [block, {'type': 'text', 'text': P.PHOTO_USER.format(
        crop=crop or '(선택 안 함)', history=history_text(history), question=question)}], max_tokens=400)
    for r in results:
        usage.add(r)
    data = data or {}
    yield 'intent', {'intent': '병해충'}
    symptoms = data.get('symptoms') if isinstance(data.get('symptoms'), str) else ''
    # 작물 사진이 아니면 다시 찍어 달라고, 흐리거나 멀어서 판단하기 어려우면 다른 사진을 보내 달라고 안내한다 (답변 LLM 없음)
    notice = (P.PHOTO_NOT_CROP if not data.get('is_crop') or not symptoms.strip()
              else P.PHOTO_UNCLEAR if data.get('clear') is False else None)
    if notice:
        yield 'delta', {'text': notice}
        yield done('병해충', notice, [], disclaimer=False)
        return
    seen = data.get('crop') if isinstance(data.get('crop'), str) else None
    # 작물을 모르면 자료를 찾을 수 없다. 한 번은 작물을 되묻고(화면이 다음 질문에 같은 사진을 함께 보낸다), 되물은 뒤에도 모르면 사진만 보고 답한다
    asked = bool(history) and history[-1]['role'] == 'assistant' and history[-1]['content'] == P.PHOTO_ASK_CROP
    if not crop and not seen and not asked:
        yield 'delta', {'text': P.PHOTO_ASK_CROP}
        result = done('병해충', P.PHOTO_ASK_CROP, [], disclaimer=False)
        result[1]['need_crop'] = True
        yield result
        return
    q_crop = crop or (seen if seen in known else None)
    evidence = []
    if q_crop:  # 품목표에 있는 작물만 자료를 찾는다 (다른 작물 자료를 이 작물 것처럼 쓰지 않게)
        yield 'status', {'step': 'search', 'message': '농촌진흥청 자료를 찾는 중'}
        queries = [q for q in (data.get('queries') or []) if isinstance(q, str)][:4]
        evidence = retrieve.search(f'{symptoms} {question}', crop=q_crop, queries=queries, size=EVIDENCE_SIZE)
    if evidence:
        yield 'status', {'step': 'answer', 'message': f'근거 {len(evidence)}건으로 답변을 쓰는 중'}
        system, lead = P.ANSWER_SYSTEM, ''
        content = P.ANSWER_USER.format(
            crop=q_crop, role=P.INTENT_LABELS['병해충'], role_format=P.ROLE_FORMAT['병해충'],
            question=f'{question}\n(사진에서 본 증상: {symptoms})\n({P.PHOTO_MORE})',
            evidence=retrieve.format_evidence(evidence))
    else:
        # 품목표에 없는 작물이거나 자료가 없다 → 사진만 보고 답하고, 추정이라는 안내를 맨 앞에 붙인다
        yield 'status', {'step': 'answer', 'message': '사진을 보고 답변을 쓰는 중'}
        system, lead = P.PHOTO_ONLY_SYSTEM, P.PHOTO_ONLY_NOTICE + '\n\n'
        content = [block, {'type': 'text', 'text': P.PHOTO_ONLY_USER.format(
            crop=seen or '(알 수 없음)', question=question, symptoms=symptoms)}]
        yield 'delta', {'text': lead}
    text = ''
    for kind, value in _stream_answer(system, content, evidence, usage):   # 1000 토큰으로는 마지막 줄(추가 사진 요청)이 잘렸다
        if kind == 'answer':
            text = value['text']
        else:
            yield kind, value
    yield done('병해충', lead + text, None, evidence=evidence)


def run(user, question, item, history, today, recommend, market=None, image=None):
    """질문 1건 처리. market: 화면에서 보던 시장(시세 상담에서 질문에 시장이 없을 때 쓴다). image: 사진(있으면 _photo로). 이벤트: status, intent, delta, sources, final(본문·출처·역할·사용량·캐시 여부)

    recommend(user, item, volume_kg, desired_date) → (status, data, meta): prices의 판매 추천 계산.
    """
    usage = Usage()
    crop = crop_util.crop_name(item.name) if item else None
    known = known_crop_names()

    def done(intent, text, sources, disclaimer=True, evidence=None, cached=False, guide_links=None):
        body, cites = _final(text, evidence or [], disclaimer)
        data = {'intent': intent, 'answer': body, 'sources': sources if sources is not None else cites,
                'usage': usage, 'cached': cached}
        if guide_links is not None:
            data['guide_links'] = guide_links
        return 'final', data

    if image:
        yield from _photo(question, image, crop, known, usage, done, history)
        return

    # 1) 규칙: 다른 품목·범위 밖 (LLM 없음, REQ-CHT-004)
    notice = rule_check(question, crop, known)
    if notice:
        yield 'intent', {'intent': '범위밖'}
        yield 'delta', {'text': notice}
        yield done('범위밖', notice, [], disclaimer=False)
        return

    # 2) 같은 질문 캐시 (REQ-NFR-002). 대화 첫 질문만 (앞 대화에 따라 뜻이 바뀌는 질문을 피하려고)
    # 내 농사 목록은 LLM에 들어가 답을 바꿀 수 있다 → 열쇠에 넣어, 내 농사가 같은(또는 없는) 회원끼리만 답을 나눈다
    # 내 농사의 물량은 넣지 않는다: 판매 도구가 서버에서 직접 찾아 쓴다 (agent_tools.sale_recommendation)
    farms = '\n'.join(f'- {f.item.name}: {f.get_stage_display()}' for f in T.my_farms(user)) or '(없음)'
    key = answer_cache_key(today, crop, farms, question)
    use_cache = not history
    if use_cache:
        hit = cache.get(key)
        if hit:
            yield 'intent', {'intent': hit['intent']}
            yield 'delta', {'text': hit['answer']}
            yield 'final', {**hit, 'usage': usage, 'cached': True}
            return

    # 3) 에이전트: 도구를 골라 부르고, 도구가 돌려준 근거만으로 답한다 (REQ-AGT-009)
    ctx = T.Context(user=user, question=question, item=item, crop=crop, known=known, history=history, today=today,
                    recommend=recommend, market=market)
    failed = []

    def execute(name, inp):
        try:
            return T.run(ctx, name, inp)
        except StoreUnavailable as exc:   # 검색 저장소 장애는 도구 실패로 넘기지 않고 SSE 오류로 알린다
            failed.append(exc)
            return '자료 검색을 쓸 수 없습니다.'

    content = P.AGENT_USER.format(today=f'{today.isoformat()} ({T.WEEKDAYS[today.weekday()]}요일)', crop=crop or '(선택 안 함)',
                                  farms=farms, history=history_text(history), question=question)
    yield 'status', {'step': 'think', 'message': '질문을 이해하는 중'}
    f, intent_sent, step, left, called, shown = None, False, None, 0, False, False   # shown: 이 응답의 글을 화면에 보냈다
    held = ''   # 유효한 근거 번호가 처음 나올 때까지 모아 두는 글. 끝까지 안 나오면 화면에 보내지 않고 버린다 (REQ-CHT-003)
    for event in llm.stream_tools(P.AGENT_SYSTEM, [{'role': 'user', 'content': content}], T.defs(), execute,
                                  max_tokens=1500, max_rounds=MAX_TOOL_ROUNDS):
        kind = event[0]
        if kind == 'delta':
            if not ctx.evidence:   # 근거가 없을 때 쓴 글(머리말·잡담)은 내보내지 않는다
                continue
            if f is None:
                f = LineFilter(ctx.evidence)
            out = held + f.feed(event[1])
            if not shown and not cited(out, ctx.evidence.values()):   # 실제로 있는 근거 번호를 댄 인용이 나와야 내보낸다
                held = out
                continue
            held = ''
            if out:
                if not intent_sent:
                    yield 'intent', {'intent': ctx.intent()}
                    intent_sent = True
                shown = True
                yield 'delta', {'text': out}
        elif kind == 'tool':
            called = True
            status = T.status(event[1])
            if status and status['step'] != step:
                step = status['step']
                yield 'status', status
        elif kind == 'tool_done':
            if failed:
                raise failed[0]
            left -= 1
            if left == 0:   # 이 응답이 부른 도구를 모두 실행했다
                if ctx.direct and not ctx.evidence:
                    break   # 되묻거나 안내만 하면 된다 (답변 LLM을 부르지 않는다)
                if ctx.evidence:
                    yield 'status', {'step': 'answer', 'message': f'근거 {len(ctx.evidence)}건으로 답변을 쓰는 중'}
        else:   # round: 응답 하나가 끝났다. event[2] = 이 응답이 부른 도구 수
            usage.add(event[1])
            if event[2]:    # 도구를 부른 응답에 섞인 글(머리말)은 버린다
                f, step, left, held = None, None, event[2], ''
                if shown:   # 근거가 생긴 뒤 쓴 글은 이미 화면에 나갔다 → 화면도 지우게 한다 (docs/api.md 2.7 reset)
                    yield 'reset', {}
                shown = False

    evidence = list(ctx.evidence.values())
    text = ''
    if evidence and f is not None:
        tail = held + f.flush()
        # 유효한 근거 번호가 하나도 없는 답은 버린다 (없는 번호만 댔거나 번호를 쓰지 않았다). 이런 글은 held에만 있어 화면에 나가지 않았다
        sources = cited(f.text(), evidence)
        if sources:
            text = f.text()
            if not intent_sent:
                yield 'intent', {'intent': ctx.intent()}
            if tail:
                yield 'delta', {'text': tail}
            # 내 농사에 등록한 물량으로 계산했다는 것은 서버가 덧붙인다 (LLM에 맡기지 않는다). 답이 그 판매 추천 근거를 인용했을 때만, 한 번만
            for note in dict.fromkeys(ctx.evidence[s['n']].get('volume_note') for s in sources):
                if note:
                    yield 'delta', {'text': f'\n\n{note}'}
                    text = f'{text}\n\n{note}'
    if not text:
        # 답을 쓰지 못한 경우: 정해진 문구로 안내한다
        if shown:   # 방어: 이미 내보낸 글이 마지막 검사에서 떨어졌으면 화면에서도 지운다
            yield 'reset', {}
        if ctx.direct:      # 되묻거나 안내할 문구가 있다 (다른 도구의 근거가 있어도 답을 쓰지 못했으면 이 문구)
            intent, msg, disclaimer = *ctx.direct, False
        elif called:        # 도구를 불렀지만 근거가 없거나, 근거를 대지 못한 답이다 (도구가 실패해 역할을 모르면 범위밖으로 적는다)
            intent, msg, disclaimer = (ctx.tried or ['범위밖'])[0], f'{P.NOT_FOUND}. 다른 표현으로 물어보시거나 가까운 농업기술센터에 문의해 주세요.', True
        else:               # 도구를 부르지 않았다 = 범위 밖 (REQ-CHT-004)
            intent, msg, disclaimer = '범위밖', P.OUT_OF_SCOPE, False
        if not intent_sent:
            yield 'intent', {'intent': intent}
        yield 'delta', {'text': msg}
        yield done(intent, msg, [], disclaimer=disclaimer)
        return

    links = None
    if 'search_docs' in ctx.used:
        # 원문 링크 (REQ-CHT-007): 선택·질문 작물의 길잡이 목차에서 찾는다. 길잡이가 없으면 빈 목록
        try:
            links = guide.links_for(ctx.search[0], ctx.search[1], question, ctx.queries)
        except Exception:  # 링크는 덤이라 목차 파일 문제로 답변을 잃지 않는다
            logger.exception('guide links failed')
            links = []
    result = done(ctx.intent(), text, None, evidence=evidence, guide_links=links)
    if ctx.recommendation:
        result[1]['recommendation'] = ctx.recommendation
    # 자료 검색만 시도해 답한 것만 저장한다 (내 농사·날씨·알림·가격 도구는 빈 결과였어도 시도했으면 저장하지 않는다)
    if use_cache and set(ctx.called) == {'search_docs'}:
        cache.set(key, {k: result[1][k] for k in ('intent', 'answer', 'sources', 'guide_links')}, ANSWER_CACHE_SECONDS)
    yield result

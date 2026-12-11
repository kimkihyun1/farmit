"""할 일 방법 설명 (K67, REQ-AGT-006). 할 일 1건을 어떻게 하는지 재배 자료(RAG)에서 찾아 쉬운 말로 설명한다.

흐름: 하이브리드 검색(내 농사 품목 자료) → LLM 1번(JSON: 설명 + 어려운 용어 이름) → 줄마다 약제 사용량 치환·없는 근거 번호 제거
→ 인용된 근거만 출처로 → 용어 뜻은 용어 풀이(farming.glossary)에서 찾은 것만 붙인다 (LLM이 뜻을 쓰지 않는다).
자료가 없으면 LLM을 부르지 않는다. 근거를 하나도 인용하지 않은 설명은 보여 주지 않는다.
"""
from chat.prompts import DISCLAIMER, NOT_FOUND
from chat.service import LineFilter, cited
from farming import glossary
from rag import crops as crop_util
from rag import llm, retrieve

EVIDENCE_SIZE = 6
MAX_TERMS = 3
NO_DATA = f'{NOT_FOUND}. AI 챗봇에 물어보시거나 가까운 농업기술센터에 문의해 주세요.'
# 가격·판매 추천에서 나온 할 일은 재배 자료로 설명할 것이 없다 (LLM을 부르지 않고 안내한다)
SALE_TYPES = {'recommendation', 'price_fact'}
SALE_NOTICE = '판매 시기와 시장을 고르는 일입니다. 판매 추천 화면에서 시장별·주별 예상 수령액을 확인해 보세요.'

SYSTEM = f"""\
너는 농촌진흥청 자료로 농작업 방법을 알려 주는 농업기술 상담사다. 농사를 처음 짓는 사람이 [할 일]을 실제로 할 수 있게 설명한다.

규칙:
- [근거]에 있는 내용만 쓴다. 근거에 없는 방법·수치·시기는 추측하거나 일반 상식으로 채우지 않는다
- steps에는 하는 순서대로 "1. ", "2. " 번호를 붙여 한 줄에 한 단계씩 쓴다. 3~6단계, 단계마다 한두 문장. 쉬운 말, 존댓말
- 단계마다 끝에 그 내용이 실제로 들어 있는 근거 번호를 [근거 n] 형식으로 붙인다. [근거] 목록에 없는 번호는 쓰지 않는다
- 이 할 일을 하는 방법이 근거에 없으면 steps를 빈 문자열로 둔다
- 농약·약제의 사용량, 희석 배수 같은 수치는 근거에 있어도 쓰지 않는다. 필요하면 "등록된 사용 기준을 확인하세요"라고 쓴다
- 다른 작물에 대한 근거 내용을 이 작물의 내용처럼 쓰지 않는다. [할 일]과 관계없는 시설·작업(예: 과수원 할 일에 비닐하우스 관리)은 근거에 있어도 쓰지 않는다
- 현장기술지원·현장애로기술사례 근거는 특정 농가의 사례다. 일반 원칙처럼 단정하지 않는다
- terms에는 steps에 쓴 말 중 처음 농사짓는 사람이 모를 농업 용어를 최대 {MAX_TERMS}개, steps에 쓴 그대로 넣는다. 뜻은 쓰지 않는다. 없으면 빈 목록
- 굵게(**)·제목(#)은 쓰지 않는다. 면책 문구는 쓰지 않는다 (서버가 붙인다)
- 설명 없이 JSON 객체 하나만 출력한다: {{"steps": "1. ...[근거 1]\\n2. ...[근거 2]", "terms": ["용어"]}}"""

USER = """\
[작물]
{crop}

[할 일]
{title}

[왜 오늘 하나]
{reason}

[근거]
{evidence}"""


def _base(todo):
    return {'todo_id': todo.id, 'title': todo.title, 'explanation': None, 'terms': [], 'sources': [],
            'disclaimer': DISCLAIMER}


def _terms(names, text):
    """LLM이 고른 용어 이름 → 용어 풀이에서 뜻을 찾은 것만. 설명에 없는 말·못 찾은 말은 뺀다."""
    out = []
    for name in dict.fromkeys(n.strip() for n in names if isinstance(n, str)):
        if not name or len(name) > 30 or name not in text:
            continue
        found = glossary.lookup(name)
        if found['found']:
            out.append({k: found[k] for k in ('term', 'definition', 'source', 'url')})
        if len(out) == MAX_TERMS:
            break
    return out


def explain(todo):
    """반환: (결과 dict, [LlmResult]). 결과 = {todo_id, title, explanation, terms, sources, disclaimer, message?}.
    LLM을 부르지 않았으면 두 번째 값이 빈 목록이다 (한도를 쓰지 않는다). LlmError·StoreUnavailable은 그대로 올린다."""
    base = _base(todo)
    types = {s.get('source_type') for s in todo.sources}
    if types and types <= SALE_TYPES:
        return {**base, 'message': SALE_NOTICE}, []
    item = todo.brief.farm.item
    crop = crop_util.crop_name(item.name)
    evidence = retrieve.search(f'{todo.title} {todo.reason}', crop=crop, queries=[f'{item.name} {todo.title}'],
                               size=EVIDENCE_SIZE) if crop else []
    if not evidence:
        return {**base, 'message': NO_DATA}, []
    data, results = llm.complete_json(SYSTEM, USER.format(
        crop=crop, title=todo.title, reason=todo.reason, evidence=retrieve.format_evidence(evidence)), max_tokens=1200)
    data = data or {}
    f = LineFilter([e['n'] for e in evidence])
    f.feed(data['steps'] if isinstance(data.get('steps'), str) else '')
    f.flush()
    text = f.text()
    sources = cited(text, evidence)
    if not sources:   # 근거를 대지 못한 설명은 보여 주지 않는다
        return {**base, 'message': NO_DATA}, results
    names = data.get('terms') if isinstance(data.get('terms'), list) else []
    return {**base, 'explanation': text, 'terms': _terms(names, text), 'sources': sources}, results

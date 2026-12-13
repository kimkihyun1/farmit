"""할 일 방법 설명 (K67, REQ-AGT-006). 할 일 1건을 어떻게 하는지 재배 자료(RAG)에서 찾아 쉬운 말로 설명한다.

흐름: 하이브리드 검색(내 농사 품목 자료) → LLM 1번(JSON: 설명 + 어려운 용어 이름) → 줄마다 약제 사용량 치환·없는 근거 번호 제거
→ 인용된 근거만 출처로 → 용어 뜻은 용어 풀이(farming.glossary)에서 찾은 것만 붙인다 (LLM이 뜻을 쓰지 않는다).
자료가 없으면 LLM을 부르지 않는다. 근거를 하나도 인용하지 않은 설명은 보여 주지 않는다.
"""
import re

from chat.prompts import DISCLAIMER, NOT_FOUND
from chat.service import CITE_RE, LineFilter, cited
from farming import glossary
from rag import crops as crop_util
from rag import llm, retrieve

EVIDENCE_SIZE = 6
MAX_TERMS = 3
NO_DATA = f'{NOT_FOUND}. AI 챗봇에 물어보시거나 가까운 농업기술센터에 문의해 주세요.'
# 가격·판매 추천에서 나온 할 일은 재배 자료로 설명할 것이 없다 (LLM을 부르지 않고 안내한다)
SALE_TYPES = {'recommendation', 'price_fact'}
SALE_NOTICE = '판매 시기와 시장을 고르는 일입니다. 판매 추천 화면에서 시장별·주별 예상 수령액을 확인해 보세요.'
# 특정 농가를 상담한 사례(현장애로기술사례·현장기술지원)는 방법 설명의 근거로 쓰지 않는다.
# 그 농가에만 해당하는 처방("작년에 수확을 못 했으므로 시비량을 줄인다")이 일반 방법처럼 나갔다 (2026-12-13 실제 호출). 채팅 검색은 그대로 쓴다
CASE_TYPES = {'fieldqna', 'fieldtech'}

# 할 일 제목에서 작업을 가리키는 말을 고를 때 쓴다 (_keywords)
WORD_RE = re.compile(r'[가-힣A-Za-z0-9]+')
ENDING_RE = re.compile(r'(하세요|합니다|하고|하기|해요)$')        # "보온하세요" → "보온"
VERB_RE = re.compile(r'(세요|니다|어요|아요)$')
JOSA_RE = re.compile(r'(으로|에서|을|를|이|가|은|는|에|의|도|과|와|로)$')
COMMON_WORDS = {'시작', '확인', '준비', '작업', '관리', '시기', '오늘', '내용', '대비', '점검', '미리'}
STEP_NO_RE = re.compile(r'^\d+[.)]\s*')
# 약제와 관계없는 할 일에서 지울 문장: "농약은 등록된 사용 기준을 확인하세요.", 농약이라는 말 없이 쓴 "등록된 사용 기준을 확인하세요."
# 문장 단위로 지운다 (같은 줄의 앞 문장과 근거 번호는 남는다)
PESTICIDE_NOTICE_RE = re.compile(
    r'[^.!?\n]*((농약|약제)[^.!?\n]*(사용\s*기준|등록\s*기준|안전\s*사용)|(사용|등록)\s*기준[^.!?\n]*확인)[^.!?\n]*[.!?]?\s*')
# 약제를 쓰는 할 일인지는 제목으로만 본다 (이유에 "약제 살포 전"이라고 적힌 관수 할 일은 약제 작업이 아니다)
PESTICIDE_TASK_RE = re.compile(r'농약|약제|방제|살포|살균|살충|소독|제초|약[을를]?\s*(뿌리|뿌려|치세|치기|쳐)')

SYSTEM = f"""\
너는 농촌진흥청 자료로 농작업 방법을 알려 주는 농업기술 상담사다. 농사를 처음 짓는 사람이 [할 일]을 실제로 할 수 있게 설명한다.

규칙:
- [근거]에 있는 내용만 쓴다. 근거에 없는 방법·수치·시기는 추측하거나 일반 상식으로 채우지 않는다
- 먼저 relevant를 정한다: [근거] 가운데 [할 일]을 하는 일반적인 방법이 실제로 적힌 근거의 번호만 넣는다.
  같은 작물의 다른 작업·병해충·재해를 다룬 근거, 특정 농가를 진단한 사례(현장기술지원·현장애로기술사례)에서 그 농가에만 해당하는 처방은 넣지 않는다. 없으면 빈 목록
- steps는 relevant에 넣은 근거만으로 쓴다. relevant가 빈 목록이면 steps를 빈 문자열로 둔다 (relevant에 없는 번호를 붙인 단계는 서버가 지운다)
- steps에는 하는 순서대로 "1. ", "2. " 번호를 붙여 한 줄에 한 단계씩 쓴다. 단계마다 한두 문장. 쉬운 말, 존댓말
- 근거에 있는 만큼만 쓴다. 최대 6단계이고, 근거가 한두 단계뿐이면 그만큼만 쓴다. 단계 수를 채우려고 지어내지 않는다
- 단계마다 끝에 그 내용이 실제로 들어 있는 근거 번호를 [근거 n] 형식으로 붙인다. [근거] 목록에 없는 번호는 쓰지 않는다. 근거 번호가 없는 단계는 서버가 지운다
- 이 할 일을 하는 방법이 근거에 없으면 steps를 빈 문자열로 둔다. 같은 작물의 다른 작업·재해를 다룬 근거로 방법을 만들지 않는다
- [왜 오늘 하나]는 참고만 한다. 거기 나온 날씨·재해의 대응 방법이 아니라 [할 일] 자체를 하는 방법을 쓴다
- [할 일]이 농약·약제를 쓰는 일이 아니면 농약 이야기나 "사용 기준을 확인하세요" 같은 안내를 단계로 쓰지 않는다
- 농약·약제의 사용량, 희석 배수 같은 수치는 근거에 있어도 쓰지 않는다. 약제를 쓰는 일이면 "등록된 사용 기준을 확인하세요"라고 쓴다
- 다른 작물에 대한 근거 내용을 이 작물의 내용처럼 쓰지 않는다. [할 일]과 관계없는 시설·작업(예: 과수원 할 일에 비닐하우스 관리)은 근거에 있어도 쓰지 않는다
- 현장기술지원·현장애로기술사례 근거는 특정 농가의 사례다. 일반 원칙처럼 단정하지 않는다
- terms에는 steps에 쓴 말 중 처음 농사짓는 사람이 모를 농업 용어를 최대 {MAX_TERMS}개, steps에 쓴 그대로 넣는다. 뜻은 쓰지 않는다. 없으면 빈 목록
- 굵게(**)·제목(#)은 쓰지 않는다. 면책 문구는 쓰지 않는다 (서버가 붙인다)
- 설명 없이 JSON 객체 하나만 출력한다: {{"relevant": [1, 2], "steps": "1. ...[근거 1]\\n2. ...[근거 2]", "terms": ["용어"]}}"""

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


def _keywords(title, crop_words):
    """할 일 제목 → 작업을 가리키는 말. 조사·"~하세요"를 떼고, 작물 이름과 어떤 자료에나 나오는 말은 뺀다.
    형태소 분석 없이 하는 어림이다: "관수 시설을 보온하세요" → 관수·시설·보온, "밑거름을 주세요" → 밑거름."""
    words = []
    for token in WORD_RE.findall(title):
        word = ENDING_RE.sub('', token)
        if word == token:
            if VERB_RE.search(token):   # "주세요", "챙기세요", "시기입니다": 작업 이름이 아니다
                continue
            word = JOSA_RE.sub('', token)
        if len(word) >= 2 and word not in COMMON_WORDS and word not in crop_words and word not in words:
            words.append(word)
    return words


def _about_task(evidence, words):
    """근거 중 할 일을 실제로 다루는 것만: 작업을 가리키는 말의 절반 이상이 제목·본문에 나와야 한다.
    같은 작물의 자료라는 것만으로는 근거가 되지 않는다 (밑거름 할 일에 우박 피해 자료)."""
    if not words:
        return evidence
    need = (len(words) + 1) // 2
    # 띄어쓰기만 다른 말("열매솎기"와 "열매 솎기")을 놓치지 않게, 비교할 때만 공백을 뺀다
    return [e for e in evidence if sum(w in re.sub(r'\s+', '', f"{e['title']} {e['text']}") for w in words) >= need]


def _steps(raw, pesticide_task, valid):
    """LLM이 쓴 steps → 줄마다 안전 처리(약제 사용량 치환·없는 근거 번호 제거)한 뒤, 유효한 근거 번호가 있는 단계만 남기고 번호를 다시 매긴다.
    약제와 관계없는 할 일이면 "농약 사용 기준 확인" 같은 안내 단계도 뺀다 (공통 면책 문구가 이미 알려 준다)."""
    f = LineFilter(valid)
    kept = []
    for line in raw.split('\n'):
        if not pesticide_task:
            line = PESTICIDE_NOTICE_RE.sub('', line)
        line = STEP_NO_RE.sub('', f.feed(line + '\n').strip())
        if CITE_RE.search(line) and CITE_RE.sub('', line).strip():   # 안내 문장을 지우고 근거 번호만 남은 줄은 버린다
            kept.append(line)
    return '\n'.join(f'{i}. {line}' for i, line in enumerate(kept, 1))


def explain(todo):
    """반환: (결과 dict, [LlmResult]). 결과 = {todo_id, title, explanation, terms, sources, disclaimer, message?}.
    LLM을 부르지 않았으면 두 번째 값이 빈 목록이다 (한도를 쓰지 않는다). LlmError·StoreUnavailable은 그대로 올린다."""
    base = _base(todo)
    types = {s.get('source_type') for s in todo.sources}
    if types and types <= SALE_TYPES:
        return {**base, 'message': SALE_NOTICE}, []
    item = todo.brief.farm.item
    crop = crop_util.crop_name(item.name)
    # 검색은 할 일 제목(작업 이름)으로만 한다. 이유(reason)의 날씨·재해 말이 검색을 끌고 가면 그 재해 자료가 근거로 올라온다
    # 넉넉히 찾아 농가 사례를 빼고, 할 일을 다루는 근거를 고른 뒤에 앞에서 EVIDENCE_SIZE개만 쓴다 (검색 모듈은 건드리지 않는다).
    # 먼저 자르면 7번째 뒤에 있는 맞는 자료를 잃는다. 근거 번호는 검색 결과의 번호 그대로라 건너뛸 수 있다 (LLM 입력·relevant·출처가 같은 번호를 쓴다)
    found = retrieve.search(todo.title, crop=crop, queries=[f'{item.name} {todo.title}'], size=EVIDENCE_SIZE * 3) if crop else []
    evidence = _about_task([e for e in found if e.get('source_type') not in CASE_TYPES],
                           _keywords(todo.title, {crop, item.name}))[:EVIDENCE_SIZE]
    if not evidence:
        return {**base, 'message': NO_DATA}, []
    data, results = llm.complete_json(SYSTEM, USER.format(
        crop=crop, title=todo.title, reason=todo.reason, evidence=retrieve.format_evidence(evidence)), max_tokens=1200)
    data = data or {}
    # 인용할 수 있는 근거 = LLM이 "이 할 일의 방법이 실제로 적혀 있다"고 고른 것(relevant)뿐. 같은 호출에서 받아 호출 수는 그대로다.
    # 말 겹침 검사(_about_task)만으로는 "나무"처럼 흔한 말로 무관한 근거가 통과한다 (2026-12-13 실제 호출)
    picked = data.get('relevant') if isinstance(data.get('relevant'), list) else []
    valid = [e['n'] for e in evidence if any(type(n) is int and n == e['n'] for n in picked)]
    text = _steps(data['steps'] if isinstance(data.get('steps'), str) else '',
                  bool(PESTICIDE_TASK_RE.search(todo.title)), valid)
    sources = cited(text, evidence)
    if not sources:   # 근거를 대지 못한 설명은 보여 주지 않는다
        return {**base, 'message': NO_DATA}, results
    names = data.get('terms') if isinstance(data.get('terms'), list) else []
    return {**base, 'explanation': text, 'terms': _terms(names, text), 'sources': sources}, results

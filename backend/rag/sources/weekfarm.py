"""농사로 주간농사정보(weekFarmInfo) 과수 장 → 재배 방법 RAG 문서. (REQ-COL-006)

병해충·상담 사례만으로는 밑거름·전정·열매솎기 같은 재배 작업의 방법을 답할 수 없어서 넣는다.
농업기술길잡이(제4유형)·이달의 농업기술(제3유형)은 본문을 저장할 수 없고, 주간농사정보는 공공누리 제1유형이다.
홈의 "이번 주 농사 정보"(farming/weekly.py, 요약 쪽만 DB에 저장)와 같은 API·같은 키를 쓰지만 여기서는 본문을 쓴다.

흐름: 목록(weekFarmInfoList)에서 최근 ISSUES개 호 → 호마다 hwpx 첨부를 받아 글자만 뽑는다(첨부는 지우고 글자만 캐시)
→ "제n장 과수"만 잘라 작업 주제("1 / 열매 솎기(적과)")별로 나눈다 → 주제 안에서 그 작물에 해당하는 줄만 남긴다.
- "❍ (배) …" 항목, "복숭아" 같은 작은 제목 아래 줄은 다른 과종 것이라 뺀다. 과종 표시가 없는 줄은 과수 공통으로 본다
- 문서 하나 = 호 × 주제 × 작물. doc_id가 글 번호·주제 순번·작물로 정해져 다시 돌려도 같은 문서를 덮어쓴다
저장하지 않는 것(REQ-NFR-007): 작성자(writerNm), "* 자료제공: … 지도사(전화)" 줄, 연락처가 든 문장.
"""
import json
import os
import re
import tempfile
import urllib.parse
from pathlib import Path

from rag.dose_filter import NOTICE, mask_text
from rag.sources.doc_extract import ExtractError, extract
from rag.sources.fieldqna import strip_private
from rag.sources.http import CollectResult, Fetcher, SourceError
from rag.sources.nongsaro import _parse

BASE = 'http://api.nongsaro.go.kr/service/weekFarmInfo'
SOURCE_LABEL = '농촌진흥청 농사로 주간농사정보'
LICENSE = '공공누리 제1유형'
ISSUES = 52         # 최근 1년치. 작업이 한 해를 주기로 돌아오므로 1년이면 철마다 한 번씩 들어온다
MIN_TEXT = 80
# 과수 장에서 과종을 가리키는 말 (본문을 과종별로 가르는 데만 쓴다. 품목 코드가 아니다)
FRUITS = {'사과', '배', '포도', '복숭아', '감', '단감', '떫은감', '자두', '매실', '살구', '체리', '대추', '밤', '호두',
          '감귤', '만감류', '유자', '참다래', '키위', '블루베리', '무화과', '석류', '플럼코트'}

_CHAPTER = re.compile(r'제\s*\d+\s*장')
_FRUIT_CHAPTER = re.compile(r'제\s*\d+\s*장\s*과\s*수\s*$')
_TITLE = re.compile(r'[^❍○\-*※]*[가-힣]{2}')
_LABEL = re.compile(r'[❍○]\s*\(([^)]*)\)')
_BULLET = ('❍', '○', '-', '*', '※', '·', '•')
_DROP = re.compile(r'<.*>$|\(\s*맨 앞으로\s*\)$|\*?\s*자료\s*제공')   # 사진 설명, 목차 링크, 자료 제공자(실명·전화)


def _fruits_in(text):
    return {w for w in re.split(r'[^가-힣]+', text) if w in FRUITS}


def fruit_section(text):
    """본문에서 "제n장 과수"의 줄 목록 (다음 장 앞까지). 목차에도 같은 말이 있어 마지막 것을 쓴다. 없으면 []."""
    lines = [ln.strip() for ln in text.split('\n') if ln.strip()]
    starts = [i for i, ln in enumerate(lines) if _FRUIT_CHAPTER.match(ln)]
    if not starts:
        return []
    out = []
    for ln in lines[starts[-1] + 1:]:
        if _CHAPTER.match(ln):
            break
        out.append(ln)
    return out


def split_topics(lines):
    """과수 장의 줄 → [(주제 제목, 줄 목록)]. 주제는 번호만 있는 줄(1, 2, 3…) + 다음 줄(제목)로 시작한다."""
    topics, i = [], 0
    while i < len(lines):
        # 표 안의 숫자 칸을 주제 번호로 잘못 읽지 않게, 다음 차례 번호이고 그 다음 줄이 한글 제목일 때만 새 주제로 본다
        if lines[i] == str(len(topics) + 1) and i + 1 < len(lines) and _TITLE.match(lines[i + 1]):
            topics.append((lines[i + 1], []))
            i += 2
            continue
        if topics:
            topics[-1][1].append(lines[i])
        i += 1
    return topics


def crop_lines(lines, crop):
    """주제의 줄 중 crop에 해당하는 줄만. 과종 표시가 없는 줄은 공통으로 보고 남긴다."""
    out, heading, label = [], None, None
    for ln in lines:
        if _DROP.search(ln):
            continue
        if not ln.startswith(_BULLET):
            named = _fruits_in(ln)
            if named and len(ln) <= 15:      # "사과", "사과·배" 같은 작은 제목: 다음 작은 제목까지 그 과종 이야기다
                heading, label = named, None
                continue
        m = _LABEL.match(ln)
        if m or ln.startswith(('❍', '○')):   # 새 항목. "(배)"처럼 과종을 적은 항목은 딸린 줄(-, *)까지 그 과종 것이다
            label = _fruits_in(m.group(1)) if m else None
        scope = label or heading
        if not scope or crop in scope:
            out.append(ln)
    return out


def to_docs(row, text, crops):
    """목록 행 + hwpx 글자 → 문서 목록 (주제 × 과수 작물). 제목에 다른 과종만 적힌 주제는 뺀다."""
    docs = []
    subject = re.sub(r'\s+', ' ', row.get('subject', '')).strip()
    for n, (topic, lines) in enumerate(split_topics(fruit_section(text)), 1):
        topic = re.sub(r'\s+', ' ', topic)
        named = _fruits_in(topic)
        for crop in crops:
            if crop not in FRUITS or (named and crop not in named):
                continue
            body = strip_private('\n'.join(crop_lines(lines, crop)))
            if len(body) < MIN_TEXT:
                continue
            body, changes = mask_text(f'({subject} 기준 안내)\n{body}')
            if changes:
                body += f'\n\n{NOTICE}'
            docs.append({
                'doc_id': f'weekfarm_{row["cntntsNo"]}_{n}_{crop}', 'source_type': 'weekfarm',
                'source_label': SOURCE_LABEL, 'title': topic if crop in topic else f'{crop} {topic}',
                'crop_names': [crop], 'pest_name': '', 'url': '', 'license': LICENSE, 'text': body,
            })
    return docs


def hwpx_url(row):
    """fileName·downUrlList("a.hwpx|a.pdf", "주소|주소")에서 hwpx 주소. 농사로 주소가 아니거나 없으면 ''."""
    for name, url in zip(row.get('fileName', '').split('|'), row.get('downUrlList', '').split('|')):
        host = urllib.parse.urlsplit(url).hostname or ''
        if name.lower().endswith('.hwpx') and (host == 'nongsaro.go.kr' or host.endswith('.nongsaro.go.kr')):
            return url
    return ''


def collect(crops, log=print, refresh=False, max_per_crop=None):
    """작물 이름 목록 → CollectResult. max_per_crop은 볼 호 수(기본 ISSUES). 목록을 못 받으면 SourceError(호출 수 포함)."""
    key = os.environ.get('NONGSARO_WEEKFARM_KEY', '').strip()
    if not key:
        raise SourceError('NONGSARO_WEEKFARM_KEY가 없습니다')
    f = Fetcher('weekfarm', key)
    try:
        return _collect(f, key, crops, log, refresh, max_per_crop or ISSUES)
    except SourceError as e:
        e.calls = f.calls
        raise


def _issue_text(f, row, refresh):
    """그 호 hwpx의 글자. 첨부(수 MB)는 남기지 않고 글자만 캐시한다."""
    cache = f'text_{row["cntntsNo"]}'
    path = f.cache_path(cache)
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding='utf-8'))['body']
    url = hwpx_url(row)
    if not url:
        raise SourceError('hwpx 첨부 없음')
    parts = urllib.parse.urlsplit(url)
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / 'issue.hwpx'
        f.get_bytes(f'{parts.scheme}://{parts.netloc}{parts.path}', dict(urllib.parse.parse_qsl(parts.query)),
                    file, refresh=True)
        try:
            text = extract(file, 'hwpx')
        except ExtractError as e:
            raise SourceError(str(e)) from None
    f.save(cache, text)
    return text


def _collect(f, key, crops, log, refresh, issues):
    # 목록은 매주 바뀌어 캐시하지 않는다
    code, rows = _parse(f.get(f'{BASE}/weekFarmInfoList', {'apiKey': key, 'pageNo': 1, 'numOfRows': issues}))
    if code != '00':
        raise SourceError(f'주간농사정보 목록 결과코드 {code or "없음"}')
    docs, errors, empty = [], 0, 0
    for row in rows:
        if not row.get('cntntsNo', '').isdigit():     # 캐시 파일 이름·doc_id에 쓰므로 숫자만
            continue
        try:
            found = to_docs(row, _issue_text(f, row, refresh), crops)
        except SourceError as e:
            errors += 1
            log(f'  주간농사정보 {row["cntntsNo"]}: {e}')
            continue
        empty += not found
        docs += found
    # 같은 안내가 여러 주에 그대로 실린다. 목록이 최신순이므로 가장 새 호의 것만 남긴다 (검색 상위가 같은 글로 차지 않게)
    seen, unique = set(), []
    for d in docs:
        same = (d['crop_names'][0], d['title'], d['text'].split('\n', 1)[1])
        if same not in seen:
            seen.add(same)
            unique.append(d)
    docs = unique
    if errors:
        # 못 받은 호가 있으면 이번에는 반영하지 않는다 (rag_collect가 끝낸 작물의 옛 문서를 지우므로, 일부만 넣으면 문서가 빠진다)
        log(f'주간농사정보: 오류 {errors}건, 이번에는 반영하지 않음 (누적 호출 {f.calls})')
        return CollectResult([], f.calls, [], errors)
    log(f'주간농사정보: {len(rows)}개 호 → 문서 {len(docs)}건, 과수 문서가 없는 호 {empty}개 (누적 호출 {f.calls})')
    return CollectResult(docs, f.calls, [c for c in crops if c in FRUITS], 0)

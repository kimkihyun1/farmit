"""농사로 주간농사정보(weekFarmInfo) 과수 장 → 재배 방법 RAG 문서. (REQ-COL-006)

병해충·상담 사례만으로는 밑거름·전정·열매솎기 같은 재배 작업의 방법을 답할 수 없어서 넣는다.
농업기술길잡이·이달의 농업기술(제3유형)은 본문을 저장할 수 없고, 주간농사정보는 공공누리 제1유형이다.
홈의 "이번 주 농사 정보"(farming/weekly.py, 요약 쪽만 DB에 저장)와 같은 API·같은 키를 쓰지만 여기서는 본문을 쓴다.
색인하는 작물은 과수 장에 실제로 나오는 국내 재배 과종이다(SUPPORTED). 그 밖의 작물만 요청하면 아무것도 부르지 않고 끝낸다.

흐름: 목록(weekFarmInfoList)에서 최근 ISSUES개 호 → 호마다 hwpx 첨부를 받아 "제n장 과수"만 줄로 뽑는다
→ 개인정보를 지운 뒤에만 캐시한다(첨부와 다른 장은 남기지 않는다) → 작업 주제별로 나눠 그 작물에 해당하는 줄만 남긴다.
- 주제 제목은 hwpx에서 "번호 | 제목" 한 줄짜리 표다. 글자만 보면 표 안의 숫자 칸과 구분할 수 없어 표 구조로 가른다
- 과종 표시("복숭아" 작은 제목, "❍ (배) …", "- 사과: …", 표의 과종 칸, 항목 안의 과종 이름)가 있는 줄은 그 과종 것이다
- 주제 제목에 과종이 있으면 그 과종 문서만 만든다. 제목에 없고 본문에 과종 표시가 있으면 표시된 과종 문서만 만든다.
  어디에도 없으면 과수 공통이라 모든 과종의 문서가 된다 ("사과 등 과수는"처럼 예로 든 이름은 표시로 보지 않는다)
- 문서 하나 = 호 × 주제 × 작물. doc_id가 글 번호·주제 순번·작물로 정해져 다시 돌려도 같은 문서를 덮어쓴다
기존 문서를 지키는 규칙 (rag_collect는 "끝낸 작물"의 옛 문서를 새 문서로 바꾼다):
- 목록이 비었거나, 받은 호 수가 모자라거나, 문서가 0건이면 SourceError (collect_log 'fail', 옛 문서 그대로)
- 한 호라도 받기·추출·주제 나누기에 실패하면 끝낸 작물 없이 돌려준다 ('partial', 옛 문서 그대로)
- 문서가 한 건도 안 나온 작물은 끝낸 작물에서 뺀다 ('partial', 그 작물의 옛 문서 그대로)
- 호 수를 ISSUES보다 적게 주면 시험 수집이다. 만든 문서 제목만 보여 주고 문서는 저장하지 않는다 (정제 캐시는 남는다)
저장하지 않는 것(REQ-NFR-007): 작성자(writerNm)와 본문 속 그 이름, "* 자료제공: … 지도사(전화)"와 딸린 줄, 연락처가 든 문장.
"""
import functools
import itertools
import json
import os
import re
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from rag import crops as crop_util
from rag.dose_filter import NOTICE, mask_text
from rag.sources.doc_extract import _clean
from rag.sources.fieldqna import _CONTACT, _NAME_TITLE, strip_private
from rag.sources.http import CollectResult, Fetcher, SourceError
from rag.sources.nongsaro import _parse

BASE = 'http://api.nongsaro.go.kr/service/weekFarmInfo'
SOURCE_LABEL = '농촌진흥청 농사로 주간농사정보'
LICENSE = '공공누리 제1유형'
ISSUES = 52         # 최근 1년치. 작업이 한 해를 주기로 돌아오므로 1년이면 철마다 한 번씩 들어온다
MIN_TEXT = 80
# 문서를 만드는 작물 (item 테이블 품목의 작물 이름 기준). 수입·열대 과일은 과수 장에 나오지 않아 넣지 않는다
SUPPORTED = ('사과', '배', '포도', '복숭아', '감', '감귤', '자두', '참다래', '유자', '블루베리', '체리', '살구',
             '무화과', '석류', '밤', '대추', '호두')
# 과수 장에서 과종을 가리키는 말 (본문을 과종별로 가르는 데만 쓴다. 품목 코드가 아니다). 품종 이름은 crop_names.json을 쓴다
FRUITS = {'사과', '배', '포도', '복숭아', '감', '단감', '떫은감', '자두', '매실', '살구', '체리', '대추', '밤', '호두',
          '감귤', '만감류', '유자', '참다래', '키위', '블루베리', '무화과', '석류', '플럼코트', '오미자', '앵두'}
SAME = {'단감': '감', '떫은감': '감', '만감류': '감귤', '키위': '참다래'}   # 본문의 이름 → 작물 이름
COMMON_LABELS = {'공통', '공통사항', '과수 공통', '전체'}   # "❍ (공통) …": 앞 항목의 과종을 잇지 않는 라벨
TOPIC = '## '        # 주제 제목 줄 표시
TABLE = '| '         # 표의 한 행

_NAMES = '|'.join(sorted(FRUITS, key=len, reverse=True))
_PARTICLE = '(?:와|과|의|은|는|이|가|을|를|도|에)'
# "사과 등 과수는", "사과·배 등"처럼 예로 든 과종 이름
_EXAMPLE = re.compile(rf'(?<![가-힣])(?:(?:{_NAMES})(?:나무)?[·ㆍ‧,\s]+)*(?:{_NAMES})(?:나무)?\s*등(?![가-힣])')
_NIGHT = re.compile(r'낮[과·]?\s*$|^(?:의|에)?\s*(?:기온|온도|동안|사이|시간)')   # "낮과 밤의 기온", "밤 기온"의 밤
_EMBRYO = re.compile(r'의\s*(?:발육|발달|퇴화)')                                # "배의 발육"의 배(씨눈)
_FRUIT_CHAPTER = re.compile(r'제\s*\d+\s*장\s*과\s*수')
_CHAPTER = re.compile(r'제\s*\d+\s*장(?=\s|$)')
_CHAPTER_NO = re.compile(r'제\s*\d+\s*장')
_FRUIT_WORDS = re.compile(r'과\s*수')
_LABEL = re.compile(r'[❍○]\s*\(([^)]*)\)')
_BULLET = ('❍', '○', '-', '*', '※', '·', '•')
_ITEM = ('❍', '○')
_PROVIDER = re.compile(r'자료\s*제공')                       # 자료 제공자(실명·전화). 이름·번호가 다음 줄로 나뉘기도 한다
_DROP = re.compile(r'[<〈].*[>〉]|\(\s*맨 앞으로\s*\)')         # 사진 설명, 목차 링크
_CAPTION = re.compile(r'[<〈].*[>〉]')
_NUMBER = re.compile(r'[0-9]{1,12}')
_TOTAL = re.compile(r'<totalCount>\s*(\d{1,9})\s*</totalCount>')
_SUB_ITEM = re.compile(r'[-*·•]\s*([가-힣·ㆍ‧,\s]{1,12}?)\s*:')   # "- 사과: …", "- 단감 : …"
# 문장 끝이 아닌 짧은 줄만 작은 제목 후보 ("사과 겹무늬썩음병", "사과 탄저병 1차 방제", "포도 노균병(예방)")
_SUBTITLE = re.compile(r'[가-힣\d·ㆍ‧,()~\s]{1,25}(?<![다함음임됨])')
_SHORT_NAME = re.compile(r'[❍○*\-·•\s]*(?:[가-힣]{2,4}[·ㆍ‧,\s]*){0,4}')   # 제공자 목록의 이름 줄 ("○ 홍길동")


@functools.lru_cache(maxsize=1)
def _fruit_word():
    """(품종 → 작물, 과종을 가리키는 낱말 정규식).

    이름 + "나무·과원" + 조사까지만 과종으로 본다 ("복숭아순나방", "배수로", "감염", "밤낮", "배추"는 아니다).
    - 한 글자 이름(배·감·밤)은 뒤에 붙는 조사를 더 좁게 본다 ("밤에", "감이"를 과종으로 읽지 않게). 숫자 뒤("2배")도 아니다.
      같은 글자의 다른 말은 _fruits_in에서 뺀다: 밤(夜), 씨눈 배("배의 발육이 정지되어", "종자 배(胚)의" — 실제 호의 문장)
    - 품종 이름(crop_names.json)은 낱말이 그 이름일 때만 본다 ("신고하세요"는 배가 아니다)
    """
    varieties = {v: c for v, c in crop_util._table()['varieties'].items() if c in SUPPORTED}
    long = '|'.join(map(re.escape, sorted({f for f in FRUITS if len(f) > 1} | set(varieties), key=len, reverse=True)))
    short = '|'.join(sorted(f for f in FRUITS if len(f) == 1))
    return varieties, re.compile(rf'(?<![가-힣\d])(?:({long})(?:나무|과원|원)?{_PARTICLE}?'
                                 rf'|({short})(?:나무{_PARTICLE}?|와|의|은|는|도)?)(?![가-힣]|\([一-鿿])')


def _tag(el):
    return el.tag.rsplit('}', 1)[-1]


def _own_text(p):
    """문단(hp:p)이 직접 가진 글자만 (안에 든 표의 글자는 빼고)."""
    return _clean(''.join(''.join(t.itertext()) for run in p if _tag(run) == 'run' for t in run if _tag(t) == 't'))


def _table_lines(tbl):
    rows = []
    for tr in tbl:
        if _tag(tr) != 'tr':
            continue
        cells = [' '.join(filter(None, (_own_text(p) for p in tc.iter() if _tag(p) == 'p')))
                 for tc in tr if _tag(tc) == 'tc']
        cells = [c for c in cells if c]
        if cells and not all(_CAPTION.fullmatch(c) for c in cells):
            rows.append(cells)
    if len(rows) == 1:
        cells = rows[0]
        if len(cells) == 1:                 # 글상자
            return cells
        if cells[0].isdigit() and re.search('[가-힣]', cells[-1]):   # "1 | 열매 솎기(적과)"
            return [TOPIC + cells[-1]]
    return [TABLE + ' | '.join(r) + ' |' for r in rows]


def hwpx_lines(path):
    """hwpx → 줄 목록. 문단은 한 줄, 주제 제목 표는 "## 제목", 그 밖의 표는 행마다 "| 칸 | 칸 |".

    한 행짜리 표의 첫 칸이 숫자이고 끝 칸이 한글이면 주제 제목으로 본다. 본문의 자료 표가 우연히 그 모양
    (한 행, "3 | 평균")이면 구분하지 못한다.
    """
    lines = []
    with zipfile.ZipFile(path) as z:
        names = sorted((n for n in z.namelist() if re.match(r'Contents/section\d+\.xml$', n)),
                       key=lambda n: int(re.search(r'(\d+)\.xml$', n).group(1)))
        for name in names:
            for p in ET.fromstring(z.read(name)):
                if _tag(p) != 'p':
                    continue
                text = _own_text(p)
                if text:
                    lines.append(text)
                for run in p:
                    if _tag(run) == 'run':
                        for tbl in run:
                            if _tag(tbl) == 'tbl':
                                lines += _table_lines(tbl)
    return lines


def fruit_chapter(lines):
    """본문의 "제n장 과수" 줄 목록 (다음 장 앞까지). 그 장이 없으면 None.

    목차의 "제5장 과 수 13"은 쪽 번호가 붙어 맞지 않고, 그래도 여럿이면 마지막 것을 쓴다.
    "제5장"과 "과 수"가 두 줄로 나뉜 것도 받는다.
    """
    start = None
    for i, ln in enumerate(lines):
        if _FRUIT_CHAPTER.fullmatch(ln):
            start = i + 1
        elif _CHAPTER_NO.fullmatch(ln) and i + 1 < len(lines) and _FRUIT_WORDS.fullmatch(lines[i + 1]):
            start = i + 2
    if start is None:
        return None
    out = []
    for ln in lines[start:]:
        if _CHAPTER.match(ln):
            break
        out.append(ln)
    return out


def clean_chapter(lines, writer=''):
    """과수 장에서 자료 제공자 줄(딸린 이름·전화 줄 포함)과 사진 설명을 빼고, 연락처·실명을 지운 글.

    제공자 정보는 다음 주제나 다음 작업 항목 전까지다. 글머리표가 붙어도 이름뿐인 짧은 줄, 직함·연락처가 든 줄은
    제공자 목록으로 본다 ("○ 홍길동"). 그래서 제공자 줄 바로 뒤의 이름처럼 생긴 항목("❍ 우박 피해 관리")은 함께 빠진다.
    """
    out, skip = [], False
    for ln in lines:
        if _PROVIDER.search(ln):
            skip = True
            continue
        if skip and not ln.startswith(TOPIC) and (
                not ln.startswith(_ITEM) or _SHORT_NAME.fullmatch(ln) or _CONTACT.search(ln) or _NAME_TITLE.search(ln)):
            continue
        skip = False
        if not _DROP.fullmatch(ln):
            out.append(ln)
    return strip_private('\n'.join(out), writer)


def _fruits_in(text):
    """글에 적힌 과종 이름 집합 (품종 이름은 그 작물로, 단감·키위 같은 이름은 작물 이름으로)."""
    varieties, pattern = _fruit_word()
    found = set()
    for m in pattern.finditer(text):
        name = m.group(1) or m.group(2)
        if name == '밤' and (_NIGHT.search(text[:m.start()]) or _NIGHT.match(text[m.start() + 1:])):
            continue
        if name == '배' and _EMBRYO.match(text[m.start() + 1:]):
            continue
        name = varieties.get(name, name)
        found.add(SAME.get(name, name))
    return found


def _mentioned(line):
    """줄에서 과종 표시로 볼 이름 집합. 예로 든 이름("사과 등")은 뺀다."""
    return _fruits_in(_EXAMPLE.sub(' ', line))


def _heading_fruits(line):
    """과종 이름만으로 된 글("사과", "사과·배", "배나무")이면 그 과종 집합, 아니면 빈 집합."""
    if line.startswith(_BULLET + (TABLE,)) or re.search(r'\d', line):
        return set()
    words = [w for w in re.split(r'[^가-힣]+', line) if w and w != '및']
    return _fruits_in(line) if words and all(_fruits_in(w) for w in words) else set()


def scoped_lines(lines, mentions=True):
    """주제의 줄마다 누구 것인지 붙인다 → [(줄, 과종 집합 또는 None)]. None은 과수 공통이다.

    - 과종 이름만으로 된 줄은 작은 제목이다(줄은 버린다). 다음 작은 제목이나 주제 끝까지 그 과종 이야기다
    - 과종 이름이 든 짧은 줄("사과 겹무늬썩음병", "중만생종 배 수확시기")도 작은 제목이고, 그 줄은 남긴다.
      과종 이름이 없는 짧은 줄("작업 방법")은 작은 제목을 바꾸지 않는다
    - "❍ (배) …"처럼 과종을 적은 항목은 다음 ❍ 항목 전까지(딸린 -, *, ※ 줄, 표, 이어지는 문장) 그 과종 것이다.
      "(방법)", "(주의사항)" 같은 작업 라벨은 앞 항목의 과종을 잇고, "(공통)"과 라벨 없는 항목은 잇지 않는다
    - "- 사과: …"는 그 줄만 그 과종 것이다
    - 표: 머리글 칸이 과종이면 표 전체가 그 과종들 것, 첫 칸이 과종인 행은 그 행만(한 칸짜리 과종 행은 다음 과종 행 전까지)
      그 과종 것이고 나머지 행은 공통이다
    - mentions: 위 표시가 없는 줄은 그 줄에 이름이 나온 과종 것으로 본다 ("❍ 사과는 …". 예로 든 "사과 등"은 빼고).
      주제 제목에 과종이 있으면 끈다 (사과 주제 안에서 "배와 달리"가 그 줄을 배 것으로 만들지 않게)
    FRUITS에 없는 과종은 가르지 못한다 (새 과종이 실리면 FRUITS에 더한다).
    """
    def cells(row):         # 표의 칸마다 과종 집합. "사 과"처럼 띄어 쓴 이름을 붙여서 본다
        return [_heading_fruits(re.sub(r'\s+', '', c)) for c in row.strip('| ').split(' | ')]

    out, heading, label, in_table, by_fruit, columns, section = [], None, None, False, False, set(), None
    for i, ln in enumerate(lines):
        is_table, own = ln.startswith(TABLE), None
        if not is_table and not ln.startswith(_BULLET):
            named = _heading_fruits(ln)
            if named:
                heading, label, in_table = named, None, False
                continue
            if _SUBTITLE.fullmatch(ln):
                if _mentioned(ln):
                    heading, label, in_table = _mentioned(ln), None, False
                    out.append((ln, heading))
                    continue
                label = None        # "피해 예방대책" 같은 작은 제목은 앞 항목의 과종을 잇지 않는다 (과종 작은 제목은 그대로)
        if is_table:
            row = cells(ln)
            if not in_table:        # 표의 첫 행. 표가 과종별로 짜였는지 본다
                block = [ln, *itertools.takewhile(lambda x: x.startswith(TABLE), lines[i + 1:])]
                sections = any(len(r) == 1 and r[0] for r in map(cells, block))   # 한 칸짜리 과종 행이 구획을 나누는 표
                columns = set() if sections else set().union(*row)                # 머리글 칸이 과종인 표("| 구분 | 사과 | 배 |")
                by_fruit = sections or any(cells(r)[0] for r in block[1:])        # 첫 칸이 과종인 행이 있는 표
                section = None
                if columns or by_fruit:     # 여러 과종의 표는 앞 항목에 딸린 것이 아니다. 표 뒤의 주석도 그 항목을 잇지 않는다
                    label = None
            in_table = True
            if columns:             # 표 전체가 머리글의 과종들 것이다
                out.append((ln, columns))
                continue
            if by_fruit:            # 과종 행(과 그 구획)은 그 과종 것, 나머지 행은 공통
                if len(row) == 1 and row[0]:
                    section = row[0]
                out.append((ln, row[0] or section))
                continue
        elif ln.startswith(_ITEM):
            m = _LABEL.match(ln)
            if not m or m.group(1).strip() in COMMON_LABELS:
                label = None
            elif _fruits_in(m.group(1)):
                label = _fruits_in(m.group(1))
            if not label and not heading and mentions:
                label = _mentioned(ln) or None
        else:
            m = _SUB_ITEM.match(ln)
            own = _heading_fruits(m.group(1)) if m else None
        in_table = is_table
        free = _mentioned(ln) if mentions and not is_table else None
        out.append((ln, own or label or heading or free or None))
    return out


def crop_lines(lines, crop, mentions=True):
    """주제의 줄 중 crop에 해당하는 줄(그 과종 것 + 과수 공통)만."""
    return [ln for ln, scope in scoped_lines(lines, mentions) if not scope or crop in scope]


def split_topics(text):
    """정제된 과수 장 글 → [(주제 제목, 줄 목록)]."""
    topics = []
    for ln in text.split('\n'):
        if ln.startswith(TOPIC):
            topics.append((ln[len(TOPIC):].strip(), []))
        elif topics and ln.strip() and not (ln.startswith(TABLE) and all(
                _CAPTION.fullmatch(c) for c in ln.strip('| ').split(' | '))):     # 사진 설명만 든 표의 행은 뺀다
            topics[-1][1].append(ln)
    return topics


def to_docs(row, text, crops):
    """목록 행 + 정제된 과수 장 글 → 문서 목록 (주제 × 지원 작물).

    주제가 누구 것인지는 제목의 과종으로 정하고, 제목에 없으면 본문에 표시된 과종(scoped_lines)으로 정한다.
    어디에도 과종 표시가 없을 때만 과수 공통이다 (예로 든 "사과 등"은 표시가 아니다). 본문은 그 작물 줄과 공통 줄만 담는다.
    과수화상병처럼 몇몇 과종만의 주제가 다른 과종 문서로 퍼지지 않게, 문장 속 이름도 주제의 주인을 정하는 데 쓴다.
    """
    docs = []
    # 호 제목(subject)도 응답에서 온 글이다. 작성자 이름·연락처가 섞여 있으면 지운다
    subject = strip_private(re.sub(r'\s+', ' ', row.get('subject', '')).strip(), row.get('writerNm', '').strip())
    subject = subject.strip() or '주간농사정보'
    for n, (topic, lines) in enumerate(split_topics(text), 1):
        titled = _fruits_in(topic)
        scoped = scoped_lines(lines, mentions=not titled)
        # 지원하지 않는 과종(플럼코트 등)만 표시된 주제는 그 줄만 빠지고 나머지는 과수 공통이다
        named = titled or set().union(*(scope for _, scope in scoped if scope)) & set(SUPPORTED)
        for crop in crops:
            if crop not in SUPPORTED or (named and crop not in named):
                continue
            body = '\n'.join(ln for ln, scope in scoped if not scope or crop in scope)
            if len(body) < MIN_TEXT:
                continue
            body, changes = mask_text(f'({subject} 기준 안내)\n{body}')
            if changes:
                body += f'\n\n{NOTICE}'
            docs.append({
                'doc_id': f'weekfarm_{row["cntntsNo"]}_{n}_{crop}', 'source_type': 'weekfarm',
                'source_label': SOURCE_LABEL, 'title': topic if crop in titled else f'{crop} {topic}',
                'crop_names': [crop], 'pest_name': '', 'url': '', 'license': LICENSE, 'text': body,
            })
    return docs


def hwpx_url(row):
    """fileName·downUrlList("a.hwpx|a.pdf", "주소|주소")에서 hwpx 주소. http(s) 농사로 주소가 아니거나 없으면 ''.

    fileName은 확장자를 보는 데만 쓴다 (파일 경로로 쓰지 않는다).
    """
    for name, url in zip(row.get('fileName', '').split('|'), row.get('downUrlList', '').split('|')):
        try:
            parts = urllib.parse.urlsplit(url)
            host = parts.hostname or ''
        except ValueError:
            continue
        if name.lower().endswith('.hwpx') and parts.scheme in ('http', 'https') and \
                (host == 'nongsaro.go.kr' or host.endswith('.nongsaro.go.kr')):
            return url
    return ''


def collect(crops, log=print, refresh=False, max_per_crop=None):
    """작물 이름 목록 → CollectResult. max_per_crop은 볼 호 수(기본 ISSUES, 더 적으면 저장하지 않는 시험 수집).

    지원 작물(SUPPORTED)이 없으면 키도 보지 않고 빈 결과를 돌려준다. 목록을 못 받으면 SourceError(호출 수 포함).
    """
    targets = [c for c in crops if c in SUPPORTED]
    if not targets:
        log('주간농사정보: 대상 작물 없음 (과수 장에 나오는 과종만 다룬다)')
        return CollectResult([], 0, [], 0)
    issues = ISSUES if max_per_crop is None else max_per_crop
    if issues < 1:
        raise SourceError('주간농사정보 호 수(--max-per-crop)는 1 이상이어야 합니다')
    key = os.environ.get('NONGSARO_WEEKFARM_KEY', '').strip()
    if not key:
        raise SourceError('NONGSARO_WEEKFARM_KEY가 없습니다')
    f = Fetcher('weekfarm', key)
    try:
        return _collect(f, key, targets, log, refresh, issues)
    except SourceError as e:
        e.calls = f.calls
        raise


def _cached(path):
    """캐시의 글. 파일이 없거나 깨졌으면 None (다시 받는다)."""
    try:
        body = json.loads(path.read_text(encoding='utf-8'))['body']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return body if isinstance(body, str) else None


def _issue_text(f, row, refresh):
    """그 호 과수 장의 정제된 글 (과수 장이 없는 호는 ''). 정제한 글만 캐시한다.

    캐시 이름은 fruit_{글번호}. 정제 전 전체 본문을 담던 옛 캐시(text_{글번호})는 읽지 않는다.
    """
    cache = f'fruit_{row["cntntsNo"]}'
    text = None if refresh else _cached(f.cache_path(cache))
    if text is not None:
        return text
    url = hwpx_url(row)
    if not url:
        raise SourceError('hwpx 첨부 없음')
    parts = urllib.parse.urlsplit(url)
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / 'issue.hwpx'     # 첨부(수 MB)는 남기지 않는다
        f.get_bytes(f'{parts.scheme}://{parts.netloc}{parts.path}',
                    urllib.parse.parse_qsl(parts.query, keep_blank_values=True), file, refresh=True)
        try:
            lines = hwpx_lines(file)
        except Exception:                   # 손상된 zip·XML은 여러 종류의 예외를 낸다
            raise SourceError('hwpx 추출 실패') from None
    if not lines:
        raise SourceError('hwpx에 글자가 없음')
    chapter = fruit_chapter(lines)
    text = '' if chapter is None else clean_chapter(chapter, row.get('writerNm', '').strip())
    if chapter is not None and not split_topics(text):
        raise SourceError('과수 장에서 주제를 찾지 못함 (문서 형식이 바뀌었을 수 있음)')
    f.save(cache, text)
    return text


def _collect(f, key, crops, log, refresh, issues):
    # 목록은 매주 바뀌어 캐시하지 않는다
    body = f.get(f'{BASE}/weekFarmInfoList', {'apiKey': key, 'pageNo': 1, 'numOfRows': issues})
    code, rows = _parse(body)
    if code != '00':
        raise SourceError(f'주간농사정보 목록 결과코드 {code or "없음"}')
    # 글 번호는 캐시 파일 이름·doc_id에 쓰므로 숫자만 받고, 같은 번호는 한 번만 본다
    rows = list({r['cntntsNo']: r for r in rows if _NUMBER.fullmatch(r.get('cntntsNo', ''))}.values())
    if not rows:
        raise SourceError('주간농사정보 목록이 비어 있음')
    # 받아야 할 호 수 = 요청한 수와 응답이 알려 주는 전체 건수(totalCount) 중 작은 쪽. 전체 건수가 없으면 요청한 수.
    # 모자라면 응답이 불완전한 것이라 반영하지 않는다 (1개 호만 온 응답으로 1년치 문서를 바꾸지 않게)
    total = _TOTAL.search(body if isinstance(body, str) else bytes(body).decode('utf-8', 'replace'))
    expected = min(issues, int(total.group(1))) if total else issues
    if len(rows) < expected:
        raise SourceError(f'주간농사정보 목록이 {len(rows)}개 호뿐임 (받아야 할 호 {expected}개), 기존 문서 유지')
    # 새 호부터 본다 (등록일 → 글 번호). 응답 순서에 기대지 않는다
    rows.sort(key=lambda r: (r.get('regDt', ''), int(r['cntntsNo'])), reverse=True)
    docs, errors, no_chapter = [], 0, 0
    for row in rows:
        try:
            text = _issue_text(f, row, refresh)
        except SourceError as e:
            errors += 1
            log(f'  주간농사정보 {row["cntntsNo"]}: {e}')
            continue
        no_chapter += not text
        docs += to_docs(row, text, crops)
    # 같은 안내가 여러 주에 그대로 실린다. 가장 새 호의 것만 남긴다 (검색 상위가 같은 글로 차지 않게)
    seen, unique = set(), []
    for d in docs:
        same = (d['crop_names'][0], d['title'], d['text'].split('\n', 1)[1])
        if same not in seen:
            seen.add(same)
            unique.append(d)
    docs = unique
    if errors:
        # 못 읽은 호가 있으면 이번에는 반영하지 않는다 (rag_collect가 끝낸 작물의 옛 문서를 지우므로, 일부만 넣으면 문서가 빠진다)
        log(f'주간농사정보: 오류 {errors}건, 이번에는 반영하지 않음 (누적 호출 {f.calls})')
        return CollectResult([], f.calls, [], errors)
    if not docs:
        raise SourceError(f'주간농사정보 문서 0건 ({len(rows)}개 호 중 과수 장 없는 호 {no_chapter}개), 기존 문서 유지')
    if issues < ISSUES:
        for d in docs:
            log(f'  {d["doc_id"]} | {d["title"]} | {len(d["text"])}자')
        log(f'주간농사정보 시험 수집: {len(rows)}개 호 → 문서 {len(docs)}건. 저장하지 않음 '
            f'(반영하려면 호 수를 {ISSUES} 이상으로, 누적 호출 {f.calls})')
        return CollectResult([], f.calls, [], 0)
    # 문서가 나온 작물만 끝낸 작물이다. 0건인 작물은 자료가 없어진 것인지 형식이 바뀐 것인지 알 수 없어 옛 문서를 둔다
    done = [c for c in crops if any(d['crop_names'] == [c] for d in docs)]
    empty = [c for c in crops if c not in done]
    if empty:
        log(f'주간농사정보: 문서 0건인 작물 {", ".join(empty)} — 이 작물의 기존 문서는 그대로 둠')
    log(f'주간농사정보: {len(rows)}개 호 → 문서 {len(docs)}건, 과수 장이 없는 호 {no_chapter}개 (누적 호출 {f.calls})')
    return CollectResult(docs, f.calls, done, len(empty))

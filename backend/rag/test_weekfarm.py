"""주간농사정보 과수 장 → 재배 방법 문서 테스트 (REQ-COL-006, REQ-COL-008, REQ-NFR-007).

농사로 API는 부르지 않는다. 합성 hwpx(표·문단 구조만 흉내 낸 zip)와 _fetch를 바꾼 Fetcher를 쓴다.
캐시는 임시 폴더에 실제로 쓰게 해서 저장되는 내용까지 본다.
"""
import io
import json
import tempfile
import zipfile
from io import StringIO
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from rag.sources import weekfarm
from rag.sources.http import Fetcher, SourceError

DOWNLOAD = 'https://www.nongsaro.go.kr/portal/contentsFileDownload.do'
APPLE_THIN = '❍ (사과) 만개 2주 후 수정 여부가 보이면 솎기를 시작하여 6월 상순 이전에 마무리함'
APPLE_PEST = ('❍ 꽃이 진 후 붉은별무늬병과 점무늬낙엽병 감염 위험이 있어 예찰 후 방제하고, '
              '5월 상순경 복숭아순나방 제1세대가 새순과 어린 과실에 피해를 주므로 이때 중점 방제함')
COMMON = ('❍ 낙엽과 잡초, 썩은 가지는 병해충이 겨울을 나는 곳이므로 모아서 없애고, 배수로를 정비하며 '
          '관수시설은 얼지 않게 안의 물을 완전히 빼 줌. 반사필름과 부직포는 걷어 땅의 열이 막히지 않게 함')
GRAPE = ('❍ 송이 끝을 잘라 알 수를 맞춤. 송이 길이는 품종에 따라 다르게 하며 꽃이 피기 전에 끝냄. '
         '알솎기는 콩알 크기일 때 하고 결과모지는 두 눈만 남기고 자름')


def topic(no, title):
    return ('table', [[str(no), '', title]])


def table(*rows):
    return ('table', [list(r) for r in rows])


def hwpx(items):
    """문단(str)과 표(('table', 행 목록))로 된 hwpx 바이트."""
    def p(text):
        return f'<hp:p><hp:run><hp:t>{escape(text)}</hp:t></hp:run></hp:p>'

    def tbl(rows):
        trs = ''.join('<hp:tr>' + ''.join(f'<hp:tc><hp:subList>{p(c)}</hp:subList></hp:tc>' for c in r) + '</hp:tr>'
                      for r in rows)
        return f'<hp:p><hp:run><hp:tbl rowCnt="{len(rows)}">{trs}</hp:tbl></hp:run></hp:p>'

    body = ''.join(p(it) if isinstance(it, str) else tbl(it[1]) for it in items)
    xml = ('<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
           f'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">{body}</hs:sec>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('Contents/section0.xml', xml)
    return buf.getvalue()


# 한 호: 목차, 채소 장(다른 장의 제공자 이름), 과수 장(주제 4개, 표, 제공자 정보 한 줄짜리·여러 줄짜리), 화훼 장
ISSUE = [
    '목 차', '제5장 과 수 13', '제6장 화 훼 15',
    '제4장 채 소', topic(1, '마늘 관리'), '❍ 배수로를 정비함',
    '* 자료제공: 국립원예특작과학원 김채소 지도사(063-238-1111)',
    '제5장 과 수',
    topic(1, '열매 솎기(적과)'),
    APPLE_THIN,
    '- 1차 열매솎기는 중심과를 남기고 측과를 제거하며 과일 사이는 한 뼘 정도로 함',
    '- 이 기준은 박작성이 현장에서 확인한 것임',
    table(['', '', ''], ['<사과 화총>', '<사과 적과 후>']),
    '❍ (배) 생리적 낙과가 지나고 착과가 안정되면 가급적 빨리 실시',
    '- 배 열매솎기는 2∼3회 나누어 함',
    '* 자료제공: 국립원예특작과학원 이과수 지도사(063-238-2222)',
    topic(2, '병해충 방제'),
    '사과', APPLE_PEST,
    '복숭아', '❍ 세균구멍병은 잎, 가지, 과실에 발생함',
    table(['지수', '3', '2'], ['3', '평균', '미숙']),      # 표 안의 숫자·한글 칸: 주제가 아니다
    topic(3, '포도나무 전정'), GRAPE,
    topic(4, '과원 환경 정비'), COMMON,
    '* 자료제공:', '홍길동', '063-238-0000', '( 맨 앞으로)',
    '제6장 화 훼', topic(1, '국화 수확'), '❍ 사과와 관계없는 국화 이야기를 길게 적음',
]
PRIVATE = ('홍길동', '김채소', '이과수', '박작성', '063', '자료제공')


def row(no, reg='2026-05-13', ep=None, files='a.hwpx|a.pdf', urls=None, writer='박작성', subject=None):
    ep = ep or f'e{no}'
    urls = urls or f'{DOWNLOAD}?ep={ep}|{DOWNLOAD}?ep={ep}pdf'
    subject = subject or f'주간농사정보 제 {no}호 (2026.5.18.~5.24.)'
    return (f'<item><cntntsNo>{no}</cntntsNo><regDt>{reg}</regDt><subject>{subject}</subject>'
            f'<fileName>{files}</fileName><downUrlList>{escape(urls)}</downUrlList><writerNm>{writer}</writerNm></item>')


def listing(*rows, code='00', total=None):
    """목록 응답. total(전체 건수)을 주지 않으면 담긴 행 수와 같다 (자료가 그만큼뿐인 정상 응답)."""
    return (f'<response><header><resultCode>{code}</resultCode></header><body><items>'
            f'<totalCount>{len(rows) if total is None else total}</totalCount>{"".join(rows)}</items></body>'
            '</response>').encode()


class FakeFetcher(Fetcher):
    """외부 호출만 바꾼다. 캐시 읽기·쓰기는 진짜 Fetcher 그대로다."""

    def __init__(self, list_body, files=None):
        super().__init__('weekfarm', 'K', interval=0)
        self.list_body, self.files, self.urls = list_body, files or {}, []

    def _fetch(self, url, params, retries):
        self.calls += 1
        self.urls.append(url)
        if 'weekFarmInfoList' in url:
            return self.list_body
        data = self.files[dict(params)['ep']]
        if isinstance(data, Exception):
            raise data
        return data


class WeekfarmCase(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        settings = override_settings(RAG_DATA_DIR=self.data)
        settings.enable()
        self.addCleanup(settings.disable)

    def cache(self, no):
        return self.data / 'raw' / 'weekfarm' / f'fruit_{no}.json'

    def collect(self, fetcher, crops=('사과',), issues=None, log=None):
        with mock.patch.object(weekfarm, 'Fetcher', return_value=fetcher), \
                mock.patch.dict('os.environ', {'NONGSARO_WEEKFARM_KEY': 'K'}):
            return weekfarm.collect(list(crops), log=log or (lambda m: None), max_per_crop=issues)


class PrivacyTests(WeekfarmCase):
    """P0-1: 개인정보는 캐시에도 문서에도 남지 않는다."""

    def test_cache_holds_only_cleaned_fruit_chapter(self):
        f = FakeFetcher(listing(row(777)), {'e777': hwpx(ISSUE)})
        res = self.collect(f)
        saved = self.cache(777).read_text(encoding='utf-8')      # 실제로 저장된 캐시
        cached = json.loads(saved)['body']
        for word in PRIVATE + ('마늘', '국화', '맨 앞으로'):       # 제공자·작성자 이름과 전화, 다른 장
            self.assertNotIn(word, saved)
        self.assertEqual(sorted(p.name for p in self.cache(777).parent.iterdir()), ['fruit_777.json'])  # 첨부는 남지 않는다
        # 재배 방법 본문은 그대로다. 한 줄짜리 제공자 줄 뒤의 다음 주제, 여러 줄짜리 제공자 줄 앞의 본문도 남는다
        for kept in ('중심과를 남기고', '## 병해충 방제', '붉은별무늬병', '관수시설은 얼지 않게', '이 기준은'):
            self.assertIn(kept, cached)
        self.assertEqual(len(res.docs), 3)
        for d in res.docs:
            for word in PRIVATE:
                self.assertNotIn(word, d['text'] + d['title'])
            self.assertNotIn('writerNm', d)

    def test_provider_block_ends_at_next_item(self):
        text = weekfarm.clean_chapter(['## 주제', '❍ 앞 항목', '* 자료 제공 :', '홍길동', '지도사', '063-238-0000',
                                       '❍ 뒤 항목은 남는다', '- 문의: ☎ 063-238-0000 으로 연락'], '')
        self.assertEqual(text, '## 주제\n❍ 앞 항목\n❍ 뒤 항목은 남는다')

    def test_bulleted_provider_names_and_subject_are_removed(self):
        # 재리뷰 P0-3: 글머리표가 붙은 제공자 이름, 호 제목(subject)에 섞인 작성자 이름·연락처
        text = weekfarm.clean_chapter(['## 주제', '❍ 앞 항목은 그대로 남는다', '* 자료제공:', '○ 홍길동', '○ 김농업, 이과수',
                                       '○ 최원예 지도사(충남농업기술원)', '063-238-0000', '❍ 뒤 항목은 남는다', '- 딸린 줄'], '')
        self.assertEqual(text, '## 주제\n❍ 앞 항목은 그대로 남는다\n❍ 뒤 항목은 남는다\n- 딸린 줄')
        chapter = ['제5장 과 수', topic(1, '과원 환경 정비'), COMMON, '* 자료제공:', '○ 홍길동', '○ 김농업', '063-238-0000',
                   topic(2, '병해충 방제'), APPLE_PEST]
        f = FakeFetcher(listing(row(5, subject='주간농사정보 제 5호 박작성 (☎ 063-238-0000)')), {'e5': hwpx(chapter)})
        res = self.collect(f)
        saved = self.cache(5).read_text(encoding='utf-8')
        self.assertEqual(len(res.docs), 2)
        self.assertIn('## 병해충 방제', saved)                      # 제공자 목록 뒤의 다음 주제는 남는다
        for word in ('홍길동', '김농업', '박작성', '063', '☎', '자료제공'):
            self.assertNotIn(word, saved)
            for d in res.docs:
                self.assertNotIn(word, d['text'] + d['title'])
        self.assertTrue(all(d['text'].startswith('(주간농사정보 기준 안내)') for d in res.docs))

    def test_old_unclean_cache_is_not_read(self):
        old = self.data / 'raw' / 'weekfarm' / 'text_777.json'    # 옛 형식: 정제 전 전체 본문
        old.parent.mkdir(parents=True)
        old.write_text(json.dumps({'body': '제5장 과 수\n1\n옛 주제\n* 자료제공: 홍길동 지도사(063-238-0000)'}), encoding='utf-8')
        res = self.collect(FakeFetcher(listing(row(777)), {'e777': hwpx(ISSUE)}))
        self.assertNotIn('옛 주제', ''.join(d['title'] for d in res.docs))
        self.assertTrue(self.cache(777).exists())


class ParseTests(WeekfarmCase):
    def lines(self, items):
        path = self.data / 'x.hwpx'
        path.write_bytes(hwpx(items))
        return weekfarm.hwpx_lines(path)

    def test_docs_per_topic_keep_only_apple(self):
        res = self.collect(FakeFetcher(listing(row(777)), {'e777': hwpx(ISSUE)}), crops=['사과', '포도', '배추', '오미자'])
        self.assertEqual([(d['doc_id'], d['title']) for d in res.docs], [
            ('weekfarm_777_1_사과', '사과 열매 솎기(적과)'), ('weekfarm_777_2_사과', '사과 병해충 방제'),
            ('weekfarm_777_3_포도', '포도나무 전정'),            # 제목에 과종이 적힌 주제는 그 과종에만 (P1-2)
            ('weekfarm_777_4_사과', '사과 과원 환경 정비'), ('weekfarm_777_4_포도', '포도 과원 환경 정비')])
        self.assertEqual(res.done_crops, ['사과', '포도'])        # 과수가 아닌 배추, 대상이 아닌 오미자는 다루지 않는다 (P1-4)
        thin, pest, _, common, _ = (d['text'] for d in res.docs)
        self.assertNotIn('생리적 낙과', thin)        # "❍ (배)" 항목
        self.assertNotIn('2∼3회', thin)             # 그 항목에 딸린 줄
        self.assertNotIn('화총', thin)               # 사진 설명 표
        self.assertIn('복숭아순나방', pest)           # 해충 이름은 과종이 아니다
        self.assertNotIn('세균구멍병', pest)          # "복숭아" 작은 제목 아래
        self.assertNotIn('평균', pest)               # 그 아래 표
        self.assertIn('배수로', common)              # 과종 표시가 없는 주제는 과수 공통
        self.assertTrue(thin.startswith('(주간농사정보 제 777호 (2026.5.18.~5.24.) 기준 안내)'))
        for d in res.docs:
            self.assertEqual((d['source_type'], d['license']), ('weekfarm', '공공누리 제1유형'))
            self.assertEqual(d['crop_names'], [d['doc_id'].rsplit('_', 1)[1]])

    def test_table_cells_are_not_topics(self):
        # P1-1 재현 입력: 표 안에 다음 차례 번호와 한글 칸이 이어진다
        lines = self.lines(['제5장 과 수', topic(1, '과원 관리'), table(['지수', '2'], ['평균', '3']),
                            topic(2, '열매 솎기'), '❍ 사과 열매솎기 방법'])
        topics = weekfarm.split_topics(weekfarm.clean_chapter(weekfarm.fruit_chapter(lines)))
        self.assertEqual([t for t, _ in topics], ['과원 관리', '열매 솎기'])
        self.assertEqual(topics[0][1], ['| 지수 | 2 |', '| 평균 | 3 |'])
        self.assertEqual(topics[1][1], ['❍ 사과 열매솎기 방법'])

    def test_one_char_title_and_skipped_number(self):
        lines = self.lines([topic(1, '봄'), '❍ 가', topic(5, '열매 솎기'), '❍ 나'])
        self.assertEqual([t for t, _ in weekfarm.split_topics('\n'.join(lines))], ['봄', '열매 솎기'])

    def test_fruit_chapter_is_the_body_one(self):
        toc = ['목 차', '제5장 과 수 13', '제6장 화 훼 15']
        for head in (['제5장 과 수'], ['제5장 과수'], ['제5장', '과 수'], ['제 5 장  과  수']):
            with self.subTest(head=head):
                lines = toc + ['제4장 채 소', '채소'] + head + ['## 전정', '❍ 가'] + ['제6장 화 훼', '국화']
                self.assertEqual(weekfarm.fruit_chapter(lines), ['## 전정', '❍ 가'])
        self.assertIsNone(weekfarm.fruit_chapter(toc + ['제4장 채 소', '채소']))     # 목차에만 있으면 과수 장이 없는 호다

    def test_fruit_names(self):
        for text in ('복숭아순나방', '배수로', '재배', '배추', '감염', '밤낮', '밤에 물을 준다', '관수', '시기', '방법'):
            self.assertEqual(weekfarm._fruits_in(text), set(), text)
        self.assertEqual(weekfarm._fruits_in('포도나무 전정'), {'포도'})
        self.assertEqual(weekfarm._fruits_in('사과와 배'), {'사과', '배'})
        self.assertEqual(weekfarm._fruits_in('복숭아의 관리'), {'복숭아'})
        self.assertEqual(weekfarm._fruits_in('배나무'), {'배'})
        self.assertEqual(weekfarm._fruits_in('오미자'), {'오미자'})
        self.assertEqual(weekfarm._fruits_in('후지 수확'), {'사과'})      # 품종 이름 (crop_names.json)
        self.assertEqual(weekfarm._fruits_in('단감·떫은감, 키위, 만감류'), {'감', '참다래', '감귤'})   # 작물 이름으로 모은다
        # 재리뷰 P1-2: 품종 이름이 든 다른 낱말, 숫자 뒤의 "배", 밤(夜)은 과종이 아니다
        for text in ('신고하세요', '피해를 신고하고', '기존 대비 2배 증가', '낮과 밤의 기온 차이', '밤 기온이 낮으면',
                     '배의 발육이 정지되어'):       # 실제 호의 문장: 씨눈(胚)
            self.assertEqual(weekfarm._fruits_in(text), set(), text)
        for text, fruit in (('배는', '배'), ('배의 경우', '배'), ('감은', '감'), ('감나무를', '감'), ('밤은', '밤'),
                            ('밤나무 전정', '밤'), ('‘신고’ 수확', '배'), ('후지는', '사과')):
            self.assertEqual(weekfarm._fruits_in(text), {fruit}, text)

    def test_each_fruit_gets_its_own_lines(self):
        long = ' 가지를 솎아 햇빛이 고루 들게 하고 웃자란 가지는 밑동에서 잘라 내며 자른 자리에는 도포제를 바름' * 2
        text = '\n'.join(['## 전정', '사과', '❍ 사과 전정' + long, '단감', '❍ 단감 전정' + long, '❍ (배) 배 전정' + long])
        docs = weekfarm.to_docs({'cntntsNo': '1', 'subject': '제1호'}, text, ['사과', '배', '감'])
        self.assertEqual([(d['crop_names'], d['title']) for d in docs], [(['사과'], '사과 전정'), (['배'], '배 전정'), (['감'], '감 전정')])
        for doc, own in zip(docs, ('❍ 사과 전정', '❍ (배) 배 전정', '❍ 단감 전정')):
            self.assertEqual([ln[:len(own)] for ln in doc['text'].split('\n')[1:]], [own])   # 자기 과종 줄만

    def test_other_fruit_items_and_headings_are_dropped(self):
        lines = ['배나무', '❍ 배나무 항목', '- 딸린 줄', '사과·배', '❍ 함께 다루는 항목', '매실', '❍ 지원하지 않는 과종 항목',
                 '사과', '❍ 사과 항목', '| 사과 표 | 1 |']
        self.assertEqual(weekfarm.crop_lines(lines, '사과'), ['❍ 함께 다루는 항목', '❍ 사과 항목', '| 사과 표 | 1 |'])
        labelled = ['❍ (사과) 사과 항목', '- 사과 딸린 줄', '❍ (오미자) 지원하지 않는 과종 항목', '- 오미자 딸린 줄',
                    '❍ (배나무) 배 항목', '※ 배 딸린 줄']
        self.assertEqual(weekfarm.crop_lines(labelled, '사과'), labelled[:2])

    def test_work_labels_and_short_sentences_are_kept(self):
        # 과종을 적은 항목이 없는 주제의 괄호는 작업 이름이다
        work = ['❍ (관수) 물 주기', '❍ (시기) 3월', '❍ (방법) 가지를 솎음', '짧은 문장']
        self.assertEqual(weekfarm.crop_lines(work, '사과'), work)
        # P1-3 재현 입력 1: 과종 이름이 든 짧은 문장은 작은 제목이 아니다
        self.assertEqual(weekfarm.crop_lines(['사과', '사과 10개를 남긴다', '❍ 관리'], '사과'),
                         ['사과 10개를 남긴다', '❍ 관리'])
        # P1-3 재현 입력 2: 배 항목 안의 문장과 딸린 줄은 다음 항목 전까지 배 것이다
        self.assertEqual(weekfarm.crop_lines(['❍ (배) 배 내용', '사과 10개를 남긴다', '- 배 딸린 줄', '❍ 공통 항목'], '사과'),
                         ['❍ 공통 항목'])

    def test_topic_title_fruits(self):
        long = '❍ ' + '봉지는 열매솎기를 마친 뒤 씌우고 씌우기 전에 약제를 뿌려 병해충을 막음. ' * 2
        text = f'## 사과와 배 봉지 씌우기\n{long}\n## 포도나무 전정\n{long}\n## 오미자 수확\n{long}'
        docs = weekfarm.to_docs({'cntntsNo': '1', 'subject': '제1호'}, text, ['사과'])
        self.assertEqual([d['title'] for d in docs], ['사과와 배 봉지 씌우기'])

    def test_untitled_topic_belongs_to_fruits_named_in_body(self):
        # 과종 표시(제목·작은 제목·괄호)가 없어도 본문이 사과 이야기면 다른 과종 문서로 만들지 않는다
        apple = '❍ 사과는 꼭지가 빠지지 않게 손바닥으로 받쳐 들고 위로 젖혀 따며, 후지는 착색이 고루 든 것부터 2∼3회 나누어 수확함. 딴 과실은 그늘에 둠'
        plain = '❍ 낙엽과 잡초는 병해충이 겨울을 나는 곳이므로 모아서 없애고 관수시설은 얼지 않게 물을 빼 두며 복숭아순나방 피해 가지는 잘라 과원 밖에서 처리함'
        docs = weekfarm.to_docs({'cntntsNo': '1', 'subject': '제1호'}, f'## 수확 방법\n{apple}\n## 과원 정비\n{plain}',
                                ['사과', '호두'])
        self.assertEqual([d['title'] for d in docs], ['사과 수확 방법', '사과 과원 정비', '호두 과원 정비'])

    def test_subtitle_and_sub_item_with_fruit_name(self):
        # 실제 호에서 본 두 모양: "사과 겹무늬썩음병" 같은 작은 제목, "- 사과: …" 같은 딸린 줄
        tail = ' 장마철에는 포자가 빗물로 퍼지므로 비가 그친 뒤 잎이 빨리 마르도록 가지를 솎고 치료용 약제 위주로 방제함'
        lines = ['사과 겹무늬썩음병', '❍ (특징) 겹무늬' + tail, '포도 노균병', '❍ (특징) 노균' + tail,
                 '❍ 과종별 수확 방법', '- 사과: 위로 젖혀서 땀', '- 단감 : 가위로 하나씩 땀']
        self.assertEqual(weekfarm.crop_lines(lines[:4], '포도'), lines[2:4])
        self.assertEqual(weekfarm.crop_lines(lines[:4], '사과'), lines[:2])
        self.assertEqual(weekfarm.crop_lines(lines[4:], '감'), [lines[4], lines[6]])
        self.assertEqual(weekfarm.crop_lines(lines[4:], '배'), [lines[4]])

    def test_example_mention_keeps_topic_common(self):
        # 재리뷰 P1-1: 예로 든 과종 이름("사과 등")은 주제를 사과 것으로 만들지 않는다
        text = ('## 겨울철 동해 예방\n❍ 사과 등 과수는 겨울철 동해에 대비하여 원줄기를 볏짚이나 보온재로 감싸 줌\n'
                '❍ 과원 주변의 배수로를 정비하고 찬 공기가 머물지 않게 방풍망 아래쪽을 걷어 둠\n❍ 기상 정보를 지속적으로 확인함')
        docs = weekfarm.to_docs({'cntntsNo': '1', 'subject': '제1호'}, text, ['사과', '포도', '호두'])
        self.assertEqual([d['crop_names'] for d in docs], [['사과'], ['포도'], ['호두']])
        self.assertEqual(len({d['text'] for d in docs}), 1)
        self.assertIn('사과 등 과수는', docs[2]['text'])

    def test_items_and_table_rows_split_by_fruit(self):
        # 재리뷰 P1-3: 괄호·작은 제목이 없어도 항목에 적힌 과종, 표의 과종 칸으로 가른다
        pad = ' 수확한 과실은 그늘에서 열을 식힌 뒤 선별하고 상처 난 과실은 따로 골라냄'
        text = '\n'.join(['## 수확 방법', '❍ 사과는 꼭지가 빠지지 않도록 손으로 받쳐 수확함.' + pad, '- 사과 딸린 줄',
                          '❍ 포도는 송이 상태를 확인한 뒤 수확함.' + pad, '❍ 매실은 황숙기 전에 수확함.' + pad,
                          '| 과종 | 수확 방법 |', '| 사 과 | 위로 젖혀 딴다 |', '| 포도 | 가위로 송이째 자른다 |',
                          '| 플럼코트 | 손으로 딴다 |'])
        docs = weekfarm.to_docs({'cntntsNo': '1', 'subject': '제1호'}, text, ['사과', '포도', '호두'])
        self.assertEqual([d['crop_names'] for d in docs], [['사과'], ['포도']])     # 표시된 과종 문서만
        apple, grape = (d['text'].split('\n')[1:] for d in docs)
        self.assertEqual([ln[:9] for ln in apple], ['❍ 사과는 꼭지가', '- 사과 딸린 줄', '| 과종 | 수확', '| 사 과 | 위'])
        self.assertEqual([ln[:9] for ln in grape], ['❍ 포도는 송이 ', '| 과종 | 수확', '| 포도 | 가위'])

    def test_tables_seen_in_real_issues(self):
        # 실제 호에서 본 표 모양: 머리글 칸이 과종, 한 칸짜리 과종 행이 구획을 나눔, 앞 항목 뒤의 작은 제목
        by_column = ['❍ (포도) 포도 항목', '| 구 분 | 사과 | 배 | 키위 |', '| 채취 시기 | 4월 | 4월 | 5월 |', '* 표 아래 주석']
        self.assertEqual(weekfarm.crop_lines(by_column, '사과'), by_column[1:])
        self.assertEqual(weekfarm.crop_lines(by_column, '호두'), by_column[3:])
        sections = ['| 사 과 |', '| 전엽기(-2.8℃) | 개화기(-2.2) |', '| 배 |', '| 전엽기(-4.4℃) | 개화기(-2.8) |']
        self.assertEqual(weekfarm.crop_lines(sections, '배'), sections[2:])
        self.assertEqual(weekfarm.crop_lines(sections, '포도'), [])
        after = ['❍ (포도) 포도 피해 양상', '* 포도 딸린 줄', '피해 예방대책', '❍ 방상팬으로 바람을 보냄']
        self.assertEqual(weekfarm.crop_lines(after, '사과'), after[2:])

    def test_plain_titles_and_work_labels_do_not_end_fruit_scope(self):
        # 재리뷰 P1-4 사례 1~3
        one = ['사과', '❍ 첫 번째 사과 설명', '작업 방법', '❍ 두 번째 사과 설명']
        self.assertEqual(weekfarm.crop_lines(one, '사과'), one[1:])
        self.assertEqual(weekfarm.crop_lines(one, '배'), [])
        two = ['❍ (사과) 사과 수확 작업', '❍ (방법) 작업 방법 설명', '❍ (주의사항) 작업 시 주의할 점', '❍ (공통) 모두에게']
        self.assertEqual(weekfarm.crop_lines(two, '사과'), two)
        self.assertEqual(weekfarm.crop_lines(two, '배'), two[3:])
        three = ['사과 탄저병 1차 방제', '❍ 사과 쪽 설명', '포도 노균병(예방)', '❍ 포도 쪽 설명']
        self.assertEqual(weekfarm.crop_lines(three, '사과', mentions=False), three[:2])
        self.assertEqual(weekfarm.crop_lines(three, '포도', mentions=False), three[2:])

    def test_whole_topic_with_headings_items_sub_lines_and_table(self):
        topic_lines = ['❍ 모든 과종에 해당하는 항목', '사과', '❍ 사과 항목', '- 사과 딸린 줄', '작업 순서', '❍ (시기) 사과 시기',
                       '| 구분 | 값 |', '| 사과 표 | 1 |', '중만생종 배 수확시기', '❍ (배) 배 항목', '※ 배 딸린 줄',
                       '오미자', '❍ 오미자 항목', '사과·배', '❍ 둘 다 해당']
        scopes = dict(weekfarm.scoped_lines(topic_lines))
        self.assertEqual(weekfarm.crop_lines(topic_lines, '사과'),
                         ['❍ 모든 과종에 해당하는 항목', '❍ 사과 항목', '- 사과 딸린 줄', '작업 순서', '❍ (시기) 사과 시기',
                          '| 구분 | 값 |', '| 사과 표 | 1 |', '❍ 둘 다 해당'])
        self.assertEqual(weekfarm.crop_lines(topic_lines, '배'),
                         ['❍ 모든 과종에 해당하는 항목', '중만생종 배 수확시기', '❍ (배) 배 항목', '※ 배 딸린 줄', '❍ 둘 다 해당'])
        self.assertEqual(weekfarm.crop_lines(topic_lines, '호두'), ['❍ 모든 과종에 해당하는 항목'])
        self.assertEqual(scopes['❍ 오미자 항목'], {'오미자'})

    def test_hwpx_url_only_http_nongsaro(self):
        ok = {'fileName': 'a.hwpx|a.pdf', 'downUrlList': f'{DOWNLOAD}?ep=1|{DOWNLOAD}?ep=2'}
        self.assertEqual(weekfarm.hwpx_url(ok), f'{DOWNLOAD}?ep=1')
        for bad in ('https://evil.example/d?ep=1', 'ftp://www.nongsaro.go.kr/d', 'http://[bad', 'javascript:alert(1)',
                    'https://nongsaro.go.kr.evil.example/d', ''):
            self.assertEqual(weekfarm.hwpx_url({'fileName': 'a.hwpx', 'downUrlList': bad}), '', bad)


class CollectTests(WeekfarmCase):
    """P0-2, P1-4~6, P2-1: 비정상 수집은 '끝낸 작물' 없이 끝나 기존 문서를 바꾸지 않는다."""

    def test_same_input_twice_gives_same_docs_and_uses_cache(self):
        files = {'e1': hwpx(ISSUE), 'e2': hwpx(ISSUE)}
        # 응답 순서가 옛 호 먼저여도 새 호(등록일이 늦은 2번)의 글만 남는다 (P2-1)
        body = listing(row(1, reg='2026-05-06'), row(2, reg='2026-05-13'))
        first = self.collect(FakeFetcher(body, files))
        again = FakeFetcher(body, {})                                 # 첨부를 다시 받으면 KeyError가 난다
        second = self.collect(again)
        self.assertEqual([d['doc_id'] for d in first.docs],
                         ['weekfarm_2_1_사과', 'weekfarm_2_2_사과', 'weekfarm_2_4_사과'])
        self.assertEqual(first.docs, second.docs)
        self.assertEqual((first.calls, second.calls, first.done_crops, first.errors), (3, 1, ['사과'], 0))

    def test_query_string_and_file_name_are_safe(self):
        f = FakeFetcher(listing(row(3, ep='a/b@c!!', files='../../x.hwpx')), {'a/b@c!!': hwpx(ISSUE)})
        self.assertEqual(len(self.collect(f).docs), 3)
        self.assertEqual(f.urls[1], DOWNLOAD)                         # 키·인자는 주소 문자열에 붙이지 않는다
        self.assertEqual([p.name for p in self.data.rglob('*') if p.is_file()], ['fruit_3.json'])

    def test_unsupported_crops_call_nothing(self):
        with mock.patch.object(weekfarm, 'Fetcher', side_effect=AssertionError('부르면 안 된다')), \
                mock.patch.dict('os.environ', {'NONGSARO_WEEKFARM_KEY': ''}):
            res = weekfarm.collect(['배추', '오미자', '바나나'], log=lambda m: None)
        self.assertEqual((res.docs, res.calls, res.done_crops, res.errors), ([], 0, [], 0))

    def test_empty_or_invalid_list_fails(self):
        for body in (listing(), listing(row('x'), row('1;rm')), listing(row(1), code='99')):
            f = FakeFetcher(body)
            with self.assertRaises(SourceError) as ctx:
                self.collect(f)
            self.assertEqual((ctx.exception.calls, f.calls), (1, 1))

    def test_broken_issue_changes_nothing(self):
        cases = {
            'hwpx 첨부 없음': (row(2, files='a.pdf'), {}),
            '농사로가 아닌 주소': (row(2, urls='https://evil.example/d?ep=e2'), {}),
            '잘못된 주소': (row(2, urls='http://[bad'), {}),
            '내려받기 실패': (row(2), {'e2': SourceError('weekfarm HTTP 500')}),
            '손상된 파일': (row(2), {'e2': b'PK not a zip'}),
            '글자 없음': (row(2), {'e2': hwpx([])}),
            '주제를 못 나눔': (row(2), {'e2': hwpx(['제5장 과 수', '❍ 표 없이 항목만 있음'])}),
        }
        for name, (bad_row, files) in cases.items():
            with self.subTest(name):
                logs = []
                f = FakeFetcher(listing(row(1), bad_row), {'e1': hwpx(ISSUE), **files})
                res = self.collect(f, log=logs.append)
                self.assertEqual((res.docs, res.done_crops, res.errors), ([], [], 1))
                self.assertEqual(res.calls, f.calls)
                self.assertFalse(self.cache(2).exists())               # 못 읽은 호는 캐시하지 않는다
                self.assertNotIn('ep=', ''.join(logs))

    def test_no_documents_at_all_fails(self):
        cases = {
            '과수 장이 없는 호뿐': hwpx(['제4장 채 소', topic(1, '마늘 관리'), '❍ 배수로 정비']),
            '사과 내용이 없는 호뿐': hwpx(['제5장 과 수', topic(1, '포도나무 전정'), GRAPE]),
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(SourceError):
                self.collect(FakeFetcher(listing(row(1)), {'e1': data}))

    def test_issue_without_apple_is_normal(self):
        grape_only = hwpx(['제5장 과 수', topic(1, '포도나무 전정'), GRAPE])
        res = self.collect(FakeFetcher(listing(row(1), row(2), row(3, ep='none')),
                                       {'e1': hwpx(ISSUE), 'e2': grape_only, 'none': hwpx(['제4장 채 소', '채소'])}))
        self.assertEqual((len(res.docs), res.done_crops, res.errors), (3, ['사과'], 0))

    def test_corrupt_cache_is_downloaded_again(self):
        for junk in ('{깨진 json', '[]', '{"body": 3}', '{"nobody": "x"}'):
            with self.subTest(junk):
                self.cache(1).parent.mkdir(parents=True, exist_ok=True)
                self.cache(1).write_text(junk, encoding='utf-8')
                f = FakeFetcher(listing(row(1)), {'e1': hwpx(ISSUE)})
                self.assertEqual(len(self.collect(f).docs), 3)
                self.assertEqual(f.calls, 2)
                self.assertIsInstance(json.loads(self.cache(1).read_text(encoding='utf-8'))['body'], str)

    def test_crop_without_documents_is_not_done(self):
        # 재리뷰 P0-1: 문서가 나오지 않은 작물은 끝낸 작물이 아니다 (rag_collect가 그 작물의 옛 문서를 지우지 않게)
        apple_only = hwpx(['제5장 과 수', topic(1, '사과 열매 솎기'), APPLE_THIN + ' ' + APPLE_PEST])
        logs = []
        res = self.collect(FakeFetcher(listing(row(1)), {'e1': apple_only}), crops=['사과', '배', '호두'], log=logs.append)
        self.assertEqual(([d['crop_names'] for d in res.docs], res.done_crops, res.errors), ([['사과']], ['사과'], 2))
        self.assertIn('배, 호두', ''.join(logs))

    def test_short_or_duplicated_list_changes_nothing(self):
        # 재리뷰 P0-2: 요청한 호 수가 아니라 실제로 받은 서로 다른 호 수를 본다
        files = {'e1': hwpx(ISSUE), 'e2': hwpx(ISSUE)}
        cases = {
            '전체 52건 중 1건만 옴': listing(row(1), total=52),
            '같은 글 번호가 두 번': listing(row(1), row(1), total=2),
            '글 번호가 비정상인 행': listing(row(1), row('x2'), total=2),
            '전체 건수 없이 1건': b'<response><resultCode>00</resultCode><items>' + row(1).encode() + b'</items></response>',
        }
        for name, body in cases.items():
            with self.subTest(name):
                f = FakeFetcher(body, files)
                with self.assertRaises(SourceError) as cm:
                    self.collect(f)
                self.assertEqual((f.calls, cm.exception.calls), (1, 1))     # 첨부를 받기 전에 멈춘다
        # 자료가 2건뿐인 정상 응답, 같은 번호가 섞였지만 서로 다른 호가 모두 온 응답은 반영한다
        for body in (listing(row(1), row(2)), listing(row(1), row(2), row(2), total=2)):
            f = FakeFetcher(body, files)
            res = self.collect(f)
            self.assertEqual((res.done_crops, res.errors), (['사과'], 0))
            self.assertEqual(len({d['doc_id'] for d in res.docs}), len(res.docs))
        # 시험 수집: 3개를 요청해 3개가 오면 시험 수집, 2개만 오면 실패
        self.assertEqual(self.collect(FakeFetcher(listing(row(1), row(2), total=40), files), issues=2).done_crops, [])
        with self.assertRaises(SourceError):
            self.collect(FakeFetcher(listing(row(1), row(2), total=40), files), issues=3)

    def test_issue_count(self):
        ok = FakeFetcher(listing(row(1)), {'e1': hwpx(ISSUE)})
        logs = []
        res = self.collect(ok, issues=1, log=logs.append)            # 시험 수집: 제목만 보여 주고 저장하지 않는다
        self.assertEqual((res.docs, res.done_crops, res.errors, res.calls), ([], [], 0, 2))
        self.assertIn('사과 열매 솎기(적과)', ''.join(logs))
        self.assertEqual(self.collect(FakeFetcher(listing(row(1)), {}), issues=52).done_crops, ['사과'])
        for bad in (0, -1):
            f = FakeFetcher(listing(row(1)))
            with self.assertRaises(SourceError):
                self.collect(f, issues=bad)
            self.assertEqual(f.calls, 0)

    def test_collect_without_key_fails(self):
        with mock.patch.dict('os.environ', {'NONGSARO_WEEKFARM_KEY': ''}), self.assertRaises(SourceError):
            weekfarm.collect(['사과'])


class RagCollectTests(WeekfarmCase):
    """rag_collect의 문서 교체 로직까지 이어서 본다. 기존 사과 문서 3건이 있는 상태에서 시작한다."""

    OLD = [{'doc_id': f'weekfarm_9_{i}_사과', 'crop_names': ['사과'], 'title': f'옛 문서 {i}'} for i in (1, 2, 3)]

    def run_command(self, fetcher, old=None, **opts):
        from chat.management.commands import rag_collect as cmd
        written, logs = {}, []

        class FakeLog:
            def __init__(self, **kw):
                self.__dict__.update(kw)

            def save(self):
                logs.append(dict(self.__dict__))

        with mock.patch.object(weekfarm, 'Fetcher', return_value=fetcher), \
                mock.patch.dict('os.environ', {'NONGSARO_WEEKFARM_KEY': 'K'}), \
                mock.patch.object(cmd, 'read_docs', return_value=list(old or self.OLD)), \
                mock.patch.object(cmd, 'write_docs', side_effect=lambda s, d: written.update({s: d})), \
                mock.patch.object(cmd, 'CollectLog', FakeLog):
            try:
                call_command('rag_collect', source='weekfarm', stdout=StringIO(), stderr=StringIO(),
                             **{'crops': '사과', **opts})
                failed = False
            except SystemExit:
                failed = True
        return written.get('weekfarm', old or self.OLD), logs, failed      # 쓰지 않았으면 파일은 옛 문서 그대로다

    def test_empty_list_keeps_old_docs_and_is_not_success(self):
        # P0-2 재현 입력: <resultCode>00</resultCode><items/>
        f = FakeFetcher(b'<response><resultCode>00</resultCode><items/></response>')
        docs, logs, failed = self.run_command(f)
        self.assertEqual(docs, self.OLD)
        self.assertTrue(failed)
        self.assertEqual((logs[0]['status'], logs[0]['api_calls']), ('fail', 1))

    def test_broken_issue_keeps_old_docs_as_partial(self):
        f = FakeFetcher(listing(row(1), row(2)), {'e1': hwpx(ISSUE), 'e2': b'broken'})
        docs, logs, failed = self.run_command(f)
        self.assertEqual(docs, self.OLD)
        self.assertEqual((logs[0]['status'], logs[0]['api_calls'], failed), ('partial', 3, False))

    def test_normal_run_replaces_apple_docs(self):
        docs, logs, _ = self.run_command(FakeFetcher(listing(row(1)), {'e1': hwpx(ISSUE)}))
        self.assertEqual([d['doc_id'] for d in docs], ['weekfarm_1_1_사과', 'weekfarm_1_2_사과', 'weekfarm_1_4_사과'])
        self.assertEqual((logs[0]['status'], logs[0]['row_count'], logs[0]['api_calls']), ('success', 3, 2))

    def test_crop_with_no_new_docs_keeps_its_old_docs(self):
        # 재리뷰 P0-1: 사과만 문서가 나오면 사과만 바꾸고, 0건인 배·호두의 옛 문서는 그대로 둔다
        old = self.OLD + [{'doc_id': f'weekfarm_9_{i}_{c}', 'crop_names': [c], 'title': '옛 문서'}
                          for c in ('배', '호두') for i in (1, 2)]
        apple_only = hwpx(['제5장 과 수', topic(1, '사과 열매 솎기'), APPLE_THIN + ' ' + APPLE_PEST])
        docs, logs, failed = self.run_command(FakeFetcher(listing(row(1)), {'e1': apple_only}), old=old, crops='사과,배,호두')
        ids = [d['doc_id'] for d in docs]
        self.assertEqual(sorted(ids), sorted(['weekfarm_1_1_사과'] + [d['doc_id'] for d in old[3:]]))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual((logs[0]['status'], logs[0]['row_count'], failed), ('partial', 1, False))

    def test_short_list_keeps_old_docs_as_fail(self):
        # 재리뷰 P0-2: 52개 호를 요청했는데 1개 호만 온 응답으로 문서를 바꾸지 않는다
        f = FakeFetcher(listing(row(1), total=52), {'e1': hwpx(ISSUE)})
        docs, logs, failed = self.run_command(f)
        self.assertEqual((docs, failed, logs[0]['status'], logs[0]['api_calls']), (self.OLD, True, 'fail', 1))

    def test_limited_run_keeps_old_docs(self):
        # P1-6: 최신 1개 호 시험 수집이 기존 52개 호 문서를 지우지 않는다
        docs, logs, _ = self.run_command(FakeFetcher(listing(row(1)), {'e1': hwpx(ISSUE)}), max_per_crop=1)
        self.assertEqual(docs, self.OLD)
        self.assertEqual((logs[0]['row_count'], logs[0]['api_calls']), (0, 2))

    def test_other_crop_keeps_old_docs_without_calls(self):
        f = FakeFetcher(listing(row(1)), {'e1': hwpx(ISSUE)})
        docs, logs, failed = self.run_command(f, crops='배추')
        self.assertEqual((docs, f.calls, logs[0]['api_calls'], failed), (self.OLD, 0, 0, False))

    def test_issue_count_must_be_positive(self):
        for bad in (0, -1):
            f = FakeFetcher(listing(row(1)), {'e1': hwpx(ISSUE)})
            with self.assertRaises(CommandError):
                self.run_command(f, max_per_crop=bad)
            self.assertEqual(f.calls, 0)

    def test_source_is_collected_and_indexed(self):
        from chat.management.commands import rag_collect, rag_index
        from farming import diagnose
        self.assertIn('weekfarm', rag_collect.SOURCES)
        self.assertEqual(rag_index.SOURCE_TYPES['weekfarm'], 'weekfarm')
        self.assertNotIn('weekfarm', diagnose.SOURCE_TYPES)     # 증상 진단 근거가 아니다 (재배 방법)

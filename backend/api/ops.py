"""관리자용 운영 현황 API (docs/api.md 2.13, REQ-OPS-001, K74). collect_log만 읽는다.

권한은 화면 메뉴가 아니라 여기서 막는다: 비회원 401, 관리자(is_staff)가 아니면 403.
"""
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import F, Max, Q, Sum, Window
from django.db.models.functions import Coalesce, RowNumber
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAdminUser

from api.responses import ok
from prices.views import _kst_iso

from .models import CollectLog

KST = ZoneInfo('Asia/Seoul')
FAILURE_DAYS = 7
FAILURE_LIMIT = 20
ERROR_MAX_CHARS = 500

# 화면에 보일 이름. 여기 없는 출처(새 수집기)는 source 값 그대로 보인다
LABELS = {
    'at_auction': 'aT 실시간 경매', 'at_settle': 'aT 정산', 'producing_area': '주산지 계산 (aT 정산)',
    'asos': '기상청 과거 날씨', 'holiday': '공휴일', 'kosis': 'KOSIS 생산량', 'customs': '관세청 수입량',
    'ncpms_survey': '병해충 예찰', 'press': '보도자료', 'weekfarm': '주간농사정보', 'brief': '오늘 할 일 만들기',
    'rag_ncpms': '상담 자료: 병해충', 'rag_fieldqna': '상담 자료: 현장 사례', 'rag_fieldtech': '상담 자료: 현장기술지원',
    'rag_disaster': '상담 자료: 재해예방', 'rag_guide': '상담 자료: 기술길잡이', 'rag_weekfarm': '상담 자료: 주간농사 과수',
}

# 하루 한도가 확인된 API (REQ-NFR-009). 주산지 계산은 collect_log에 따로 남지만 정산 API를 같이 쓴다
QUOTAS = [
    ('aT 실시간 경매', ('at_auction',), 10000),
    ('aT 정산', ('at_settle', 'producing_area'), 10000),
]

# 비밀 값 가리기. 수집기가 저장할 때 이미 가리지만, 그렇지 않은 출처가 있을 수 있어 내보낼 때 한 번 더 가린다.
# 어디까지가 값인지 분명하지 않으면 더 넓게 가린다.
# 이름과 구분자: serviceKey= · apiKey : · "token": · X-API-Key:
# - 앞에 붙는 말도 따옴표도 없는 key: 값은 두고("Duplicate key: 2026-12-21") key = 값, key: "값"은 가린다
# - (using password: YES)와 파싱 오류 unexpected token: 뒤의 EOF · '}' · 줄 끝의 }는 비밀이 아니다
_SYMBOL = r"""[^\w\s"'\\]{1,3}"""
_NAME = r"""(?:(?:(?<=[\w-])key|token|secret|password)\\*["']?\s*[:=]\s*|(?<=["'])key\\*["']\s*:\s*""" \
        r"""|key\s*=\s*|key\s*:\s*(?=[\[({]*b?\\*["']))""" \
        rf"""(?!(?:yes|no)\)|(?<=unexpected token: )(?:(?:EOF|'{_SYMBOL}'|"{_SYMBOL}")(?:\s|\Z)|{_SYMBOL}(?:\n|\Z)))"""
_SCHEME = r'(?:bearer|basic|token)\s+'
# 값: 따옴표로 감쌌으면 닫는 따옴표까지(JSON 안의 JSON은 \"). 닫히지 않았으면 줄 끝까지
_QUOTED = r"""b?(?P<q>\\*["'])[^\n]*?(?:(?<!\\)(?P=q)|(?=\n)|\Z)"""
# 배열·객체면 닫는 괄호까지. 중첩됐거나, 잘렸거나, \가 섞여 끝이 분명하지 않으면 그 줄의 나머지와 이어지는(들여 쓴) 줄까지
_STRUCT = r"""[\[({](?:(?:[^\[\](){}"'\\]|"[^"\\\n]*"|'[^'\\\n]*')*[\])}](?=[\])}]*(?:[\s&"']|,[\s"']|\Z))""" \
          r"""|[^\n]*(?:\n[ \t\])}][^\n]*)*)"""
# 아니면 공백·&·따옴표나 다음 비밀 이름 전까지 (이름까지 삼키면 뒤의 따옴표 값이 남는다: password=a,token="b c")
_PLAIN = rf"""(?:(?!{_NAME})[^&\s'"])+"""
# URL 인코딩된 글자. %3D를 한 번 더 인코딩하면 %253D
_ENC_SPACE = r'(?:%(?:25)*20|\+|\s)*'
_ENC_QUOTE = r'(?:%(?:25)*5c)*%(?:25)*2[27]'
_SECRET_RES = [re.compile(p, re.I) for p in (
    # Authorization: Bearer xxx. 모르는 인증 방식이면 값의 끝을 알 수 없으므로 줄 끝까지
    rf"""(?P<name>authorization\\*["']?\s*[:=]\s*)(?:{_STRUCT}|(?:{_SCHEME})?{_QUOTED}|{_SCHEME}{_PLAIN}|[^\n]+)""",
    # 헤더 이름 없이 나온 Bearer 토큰. "Bearer token missing" 같은 문장은 두려고 16자부터
    r"(?P<name>\bbearer\s+)[\w.~+/=-]{16,}",
    rf"(?P<name>{_NAME})(?:{_SCHEME})?(?:{_STRUCT}|{_QUOTED}|{_PLAIN})",
    # 인코딩된 Authorization%3A%20Bearer%20xxx: 공백·따옴표 전까지
    rf"""(?P<name>authorization(?:{_ENC_QUOTE}:|(?:{_ENC_QUOTE})?{_ENC_SPACE}%(?:25)*3[ad]){_ENC_SPACE})"""
    rf"""(?:{_SCHEME})?[^\s'"]+""",
    # 인코딩된 serviceKey%3Dxxx · %22apiKey%22%3A%22xxx%22
    # - 따옴표로 감쌌으면 같은 깊이로 인코딩된 닫는 따옴표까지 (%5C%22는 값의 일부)
    # - %3D 뒤의 값은 같은 깊이의 %26(&) 전까지. %3D 뒤의 %2526은 값 안의 &다
    # - 배열·객체(%5B · %7B)와 콜론 뒤의 값은 &로 나뉘지 않으므로 공백·따옴표 전까지
    rf"""(?P<name>(?:key|token|secret|password)"""
    rf"""(?:{_ENC_QUOTE}:|(?:{_ENC_QUOTE})?{_ENC_SPACE}%(?:(?:25)*3a|(?P<eq>(?:25)*)3d)){_ENC_SPACE})(?:{_SCHEME})?"""
    r"""(?:(?:%(?:25)*5c)*%(?P<d>(?:25)*)(?P<c>2[27])"""
    r"""(?:%(?P=d)5c%(?P=d)(?:5c|2[27])|(?!%(?P=d)(?P=c))\S)*(?:%(?P=d)(?P=c))?"""
    r"""|%(?:25)*(?:5b|7b|28)[^\s'"]*"""
    r"""|(?(eq)(?:(?!%(?P=eq)26)[^&\s'"])+|[^&\s'"]+))""",
)]


def _label(source):
    return LABELS.get(source, source)


def _error_text(text):
    if not text:
        return None
    # 먼저 가리고 자른다: 키 중간에서 잘려도 앞부분이 남지 않게
    for pattern in _SECRET_RES:
        text = pattern.sub(r'\g<name>***', text)
    return text[:ERROR_MAX_CHARS]


def _run(log):
    return {'source': log.source, 'label': _label(log.source), 'status': log.status,
            'target_date': log.target_date.isoformat(), 'started_at': _kst_iso(log.started_at),
            'finished_at': _kst_iso(log.finished_at), 'row_count': log.row_count}


@api_view(['GET'])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAdminUser])
def collect_status(request):
    """출처별 마지막 수집, 오늘 API 사용량, 최근 7일 실패."""
    now = timezone.now()
    # aT 한도가 한국 자정에 초기화되므로 '오늘'은 한국 날짜다 (collectors/common/collect_log.py와 같다)
    today = timezone.localtime(now, KST).replace(hour=0, minute=0, second=0, microsecond=0)

    # '마지막'은 가장 최근에 끝난 실행이다 (api.md 2.13). 수집기는 모두 끝난 뒤 한 줄을 남긴다.
    # 끝난 시각이 비어 있으면 시작 시각으로 보고, 같은 시각이면 id가 큰 쪽이 나중이다
    logs = CollectLog.objects.annotate(ended_at=Coalesce('finished_at', 'started_at'))
    newest_first = (F('ended_at').desc(), F('id').desc())

    # 마지막 실행과 출처별 합계를 한 쿼리로 읽는다. 나눠 읽으면 그 사이에 들어온 기록 때문에 둘이 어긋난다
    by_source = {'partition_by': F('source')}
    last_runs = logs.annotate(
        nth=Window(RowNumber(), order_by=newest_first, **by_source),
        last_success_at=Window(Max('ended_at', filter=Q(status='success')), **by_source),
        calls_today=Window(Sum('api_calls', filter=Q(started_at__gte=today)), **by_source)).filter(nth=1)
    sources = [{**_run(log), 'last_success_at': _kst_iso(log.last_success_at), 'calls_today': log.calls_today or 0}
               for log in sorted(last_runs, key=lambda x: (x.ended_at, x.id), reverse=True)]
    # 확인이 필요한 출처(마지막 실행이 성공이 아닌 것)를 위로. 그 안의 최근 순은 유지된다 (안정 정렬)
    sources.sort(key=lambda s: s['status'] == 'success')

    calls = {s['source']: s['calls_today'] for s in sources}
    usage = [{'label': label, 'used': sum(calls.get(s, 0) for s in names), 'limit': limit}
             for label, names, limit in QUOTAS]

    failed = logs.filter(ended_at__gte=now - timedelta(days=FAILURE_DAYS), status__in=('fail', 'partial'))
    failures = [{'id': log.id, **_run(log), 'error_msg': _error_text(log.error_msg)}
                for log in failed.order_by(*newest_first)[:FAILURE_LIMIT]]
    return ok({'sources': sources, 'usage': usage, 'failures': failures},
              {'as_of': _kst_iso(now), 'failure_days': FAILURE_DAYS, 'failure_total': failed.count()})

"""내 농사 도우미의 도구 묶음 (K65, REQ-AGT-003). 기존 계산·조회 함수를 감싼 읽기 전용 함수들이다.

도구 하나 = fn(farm, today) → 근거 목록. 근거 모양은 채팅 근거와 같다 (rag/retrieve.format_evidence에 그대로 넣을 수 있다):
  {'title', 'source_label', 'url', 'source_type', 'text'}   ※ 번호(n)는 쓰는 쪽(에이전트)이 붙인다
자료가 없으면 빈 목록을 돌려준다. 없는 자료를 지어내지 않는 것이 이 모듈의 규칙이다.
숫자는 모두 DB·계산값 그대로다. LLM은 여기서 만든 글을 설명만 한다.
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from alerts.checklists import checklist_for
from alerts.models import Alert
from chat import price_context
from chat.service import _sales_result_text
from farming import schedule as sch
from farming import weekly as wk
from prices.forecast_views import compute_recommendation
from weather import current as wx

from . import roadmap

KST = ZoneInfo('Asia/Seoul')
UPCOMING_TASKS = 3            # 앞으로 할 농작업은 가까운 것만
PRICE_WEEKS = 5               # 가격 흐름을 볼 최근 주 수 (이번 주 포함)
ALERT_DAYS = 7                # 최근 며칠의 알림을 볼지
DEFAULT_VOLUME_KG = Decimal('100')   # 내 농사에 물량이 없을 때 판매 추천을 계산할 기준 물량
WEEKDAYS = '월화수목금토일'


def _evidence(title, lines, source_label, source_type, url=''):
    return {'title': title, 'source_label': source_label, 'url': url, 'source_type': source_type,
            'text': '\n'.join(lines)}


def _day(d):
    return f'{d.month}월 {d.day}일({WEEKDAYS[d.weekday()]})'


def farm_schedule(farm, today):
    """농작업일정에서 지금 걸친 작업과 곧 시작할 농작업."""
    now, upcoming = roadmap.split(sch.load_rows(farm.item), today)
    if not now and not upcoming:
        return []
    lines = [f"- 지금: {e['task']} ({e['kind']}, {e['period']})" for e in now] or ['- 지금 시기에 정해진 농작업은 없음']
    lines += [f"- 앞으로: {e['task']} ({e['period']}, 약 {e['slots_ahead'] * 10}일 뒤 시작)" for e in upcoming[:UPCOMING_TASKS]]
    lines.append('품목의 대표 일정이라 지역·품종에 따라 다를 수 있다.')
    return [_evidence(f'{farm.item.name} 농작업일정 ({_day(today)} 기준)', lines,
                      '농촌진흥청 농사로 농작업일정', 'farm_schedule')]


def task_schedule(farm, today, task):
    """전체 농작업일정에서 이름이 맞는 작업의 시기 (채팅이 "열매솎기는 언제 해?"에 쓴다). "꽃솎기, 열매솎기"처럼 묶인 행도 찾는다.
    맞는 작업이 없으면 전체 농작업 목록을 준다 (일정에 다른 이름으로 적힌 작업을 읽는 쪽이 찾을 수 있게)."""
    rows = sch.load_rows(farm.item)
    if not rows:
        return []
    want = re.sub(r'\s+', '', task)

    def named(r):
        name = re.sub(r'\s+', '', r['task_name'])
        return want in name or any(p and p in want for p in re.split(r'[,·/]', name))

    found = [r for r in rows if named(r)]
    work = [r for r in rows if r['kind'] == sch.KIND_WORK]
    lines = [] if found else [f"'{task}'라는 이름의 작업은 일정에 없다. 아래는 이 품목의 전체 농작업이다."]
    lines += [f"- {r['task_name']}: {r['period']}" + ('' if r['kind'] == sch.KIND_WORK else f" ({r['kind']})")
              for r in found or work]
    lines.append('품목의 대표 일정이라 지역·품종에 따라 다를 수 있다.')
    return [_evidence(f'{farm.item.name} 농작업일정 (1년 전체)', lines, '농촌진흥청 농사로 농작업일정', 'farm_schedule')]


def weekly_farm_info(farm, today):
    """이번 주 주간농사정보에서 내 품목 분야(과수·채소 등)의 요약. 품목별 자료가 아니다."""
    issue = wk.current_issue(today)
    focus = wk.focus_section(farm.item.category)
    if issue is None or not focus:
        return []
    items = next((s['items'] for s in issue.summary if s.get('section') == focus), [])
    if not items:
        return []
    lines = [f'{focus} 분야 요약 (품목별 자료가 아니라 분야 전체 내용이다)'] + [f'- {x}' for x in items]
    return [_evidence(issue.title, lines, '농촌진흥청 농사로 주간농사정보', 'weekly_farm_info', issue.pdf_url or '')]


def weather(farm, today):
    """내 위치(시군)의 현재 날씨와 오늘부터 3일 예보."""
    profile = getattr(farm.user, 'userprofile', None)
    if profile is None or profile.lat is None or profile.lng is None:
        return []
    place = f'{profile.sido} {profile.sigungu}'
    lines = []
    cur = wx.current_weather(profile.lat, profile.lng)
    if cur and cur['temp_c'] is not None:
        lines.append(f"- 지금: {cur['summary'] or '하늘 상태 모름'}, 기온 {cur['temp_c']}도")
    for d in wx.daily_forecast(profile.lat, profile.lng) or []:
        day = today.fromisoformat(d['date'])
        label = '오늘(남은 시간)' if day == today else _day(day)
        rain = f", 강수확률 최대 {d['pop_pct']:.0f}%" if d['pop_pct'] is not None else ''
        precip = f" ({'·'.join(d['precip'])})" if d['precip'] else ''
        lines.append(f"- {label}: 최저 {d['min_c']:.0f}도, 최고 {d['max_c']:.0f}도{rain}{precip}")
    if not lines:
        return []
    return [_evidence(f'{place} 날씨와 3일 예보', lines, '기상청 초단기실황·단기예보', 'weather')]


def alerts(farm, today):
    """최근 7일 안에 받은 알림 (기상특보·예찰 증가·수입량 급증)과 대응 요령. 다른 품목의 알림은 뺀다."""
    since = timezone.now() - timedelta(days=ALERT_DAYS)
    rows = (Alert.objects.filter(user=farm.user, created_at__gte=since).select_related('special_event')
            .order_by('-special_event__occurred_at'))
    out = []
    for a in rows:
        e = a.special_event
        if e.item_id is not None and e.item_id != farm.item_id:
            continue
        when = timezone.localtime(e.occurred_at, KST)
        lines = [f"{e.get_event_type_display()}, {e.sido} {e.sigungu or ''}".rstrip() + f', {_day(when.date())} 발표']
        check = checklist_for(e)
        if check:
            lines += [f'- 대비: {x}' for x in check['before']] + [f'- 사후: {x}' for x in check['after']]
        # ref·issued·valid_until은 LLM 없이 만드는 기본 할 일이 쓴다 (원본 사건 식별·발표 시각·대응할 수 있는 마지막 날)
        out.append({**_evidence(e.title, lines, e.get_event_type_display(), 'alert', e.source_url),
                    'ref': f'alert:{e.id}', 'issued': when, 'valid_until': when.date() + timedelta(days=ALERT_DAYS - 1)})
    return out


def price_trend(farm, today):
    """전국 공영도매시장의 최근 주간 가격 흐름 (정산 확정)."""
    this_week = price_context.monday(today)
    weeks = price_context.weekly_prices(farm.item, this_week - timedelta(weeks=PRICE_WEEKS - 1), today)
    if not weeks:
        return []
    lines = [f'- {w.month}월 {w.day}일 주: {round(p):,}원/kg, 거래 물량 {v / 1000:,.1f}톤' for w, (p, v) in weeks.items()]
    done = [w for w in weeks if w < this_week]    # 끝난 주끼리 비교한다 (이번 주는 아직 며칠치뿐)
    if len(done) >= 2:
        # 수집이 밀리면 가장 최근 주가 지난주가 아닐 수 있어 "지난주"라 하지 않고 날짜로 적는다
        (w1, (a, _)), (w2, (b, _)) = [(w, weeks[w]) for w in done[-2:]]
        lines.append(f'{w2.month}월 {w2.day}일 주 평균은 {w1.month}월 {w1.day}일 주보다 {(b / a - 1) * 100:+.1f}% 였다.')
    if this_week in weeks:
        lines.append('이번 주는 아직 끝나지 않아 며칠치 평균이다.')
    return [_evidence(f'{farm.item.name} 최근 주간 가격 · 전국 공영도매시장 합계', lines,
                      price_context.SOURCE_LABEL, 'price_fact')]


def sale_recommendation(farm, today):
    """판매 중인 내 농사의 시장·주별 판매 추천 (예측 품목), 예측이 없는 품목은 최근 시장별 가격."""
    if farm.stage != 'SELLING':
        return []
    volume = farm.expected_volume_kg or DEFAULT_VOLUME_KG
    status, data, meta = compute_recommendation(farm.user, farm.item, {'volume_kg': volume})
    if status != 200 or not (data['results'] or data.get('market_comparison')):
        return []
    notes = [] if farm.expected_volume_kg else ['내 농사에 물량이 없어 100kg 기준으로 계산했다.']
    basis, ref, valid_until = _basis(farm, data, meta)
    title = f'{farm.item.name} 판매 추천 계산' + (f' ({basis})' if basis else '')
    return [{**_evidence(title, [_sales_result_text(data, meta, notes=notes)], '팜잇 (aT 정산가격·주간 가격 예측)',
                         'recommendation'), 'basis': basis, 'ref': ref, 'valid_until': valid_until}]


def _basis(farm, data, meta):
    """판매 추천의 원본 자료 → (보여 줄 기준 문구, 식별 ref, 유효 기간 마지막 날). 기본 할 일이 쓴다 (Codex 3차 리뷰).
    예측 품목: 예측 기준 주(연도 포함)로 식별하고, 마지막 대상 주의 일요일까지 유효하다 (지난 대상 주는 계산에서 이미 빠진다).
    예측 없는 품목: 정산일로 식별하고, '지금 팔면'이 최근 7일 가격을 쓰므로 정산일 + 6일까지 유효하다."""
    if meta.get('base_week'):
        d = date.fromisoformat(meta['base_week'])
        last = max(date.fromisoformat(r['target_week']) for r in data['results'])
        return f'{d.month}월 {d.day}일 주 예측 기준', f'sale:{farm.item_id}:{d.isoformat()}', last + timedelta(days=6)
    if meta.get('date') and any(r['avg_price'] is not None for r in data.get('market_comparison') or []):
        # 정산일이 있고 그날 가격이 한 곳이라도 있어야 근거가 된다 (시장 목록만 있고 가격이 모두 빈 경우 제외, 4차 리뷰)
        d = date.fromisoformat(meta['date'])
        return f'{d.month}월 {d.day}일 가격 기준', f'sale:{farm.item_id}:settle:{d.isoformat()}', d + timedelta(days=6)
    return '', '', None


# 도구 이름 → (LLM에 보여 줄 설명, 함수). K66 에이전트가 이 목록으로 도구를 고른다
TOOLS = {
    'farm_schedule': ('농작업일정에서 지금 하는 작업과 곧 시작할 작업', farm_schedule),
    'weekly_farm_info': ('이번 주 농촌진흥청 주간농사정보의 내 품목 분야 요약', weekly_farm_info),
    'weather': ('내 지역의 현재 날씨와 오늘부터 3일 예보', weather),
    'alerts': ('최근 7일 안에 내 지역·품목에 나온 기상특보·병해충·수입 알림과 대응 요령', alerts),
    'price_trend': ('전국 도매시장의 최근 5주 가격 흐름', price_trend),
    'sale_recommendation': ('판매 중인 내 농사를 어느 시장에 어느 주에 팔면 좋은지 계산한 결과', sale_recommendation),
}


def run(name, farm, today):
    """도구 하나를 실행한다. 없는 이름이면 KeyError."""
    return TOOLS[name][1](farm, today)

"""내 농사 전체 일정 (REQ-AGT-002, LLM 없음). 농작업일정 행을 오늘 기준으로 '지금'과 '앞으로'로 나눈다."""
from farming import schedule as sch

SLOTS = 36   # 1년 = 월 × 상·중·하순


def split(rows, today):
    """rows: schedule.load_rows 결과. 반환: (지금 걸친 행 목록, 앞으로 시작할 농작업 목록(가까운 순))."""
    t = sch.today_index(today)
    now, upcoming = [], []
    for r in rows:
        start = sch.era_index(r['start_month'], r['start_period'])
        end = sch.era_index(r['end_month'], r['end_period'])
        length = (end - start) % SLOTS          # 해를 넘는 행도 길이는 같다
        if (t - start) % SLOTS <= length:       # 오늘이 기간 안
            now.append((r['kind'] != sch.KIND_WORK, start, sch.entry(r)))
        elif r['kind'] == sch.KIND_WORK:
            ahead = (start - t) % SLOTS         # 시작까지 남은 칸 (1~35)
            upcoming.append((ahead, r['task_name'], {**sch.entry(r), 'slots_ahead': ahead}))
    return ([e for *_, e in sorted(now, key=lambda x: x[:2])],
            [e for *_, e in sorted(upcoming, key=lambda x: x[:2])])

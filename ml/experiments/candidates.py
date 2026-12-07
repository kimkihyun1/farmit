"""[K63] 예측 후보 품목 고르기: 최근 1년 전국 정산(collect_coverage.py가 받은 data/daily/)으로 품목별 커버리지를 요약한다.

사용: python candidates.py
"""
import glob
import io
import json
import sys

import pandas as pd

from common import DATA, REPO

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")   # Windows 콘솔(cp949)에서 한글이 깨지지 않게

# 3~4주 이상 저장할 수 있다고 본 국내 생산 품목과 검토 이력. 후보를 추리는 용도이고, 켤지는 screen.py 결과로 정한다
STORABLE = {
    "0601": "운영", "0501": "운영", "0502": "운영",
    "0602": "2차", "1201": "2차", "0605": "2차", "1105": "2차", "1210": "조건부",
    "1103": "제외됨", "1101": "제외됨", "1004": "제외됨", "0611": "제외됨", "0614": "보류됨", "1209": "불필요",
    "0301": "신규", "0302": "신규", "0303": "신규", "0306": "신규", "0201": "신규",
    "0403": "신규", "0404": "신규", "0405": "신규", "0407": "신규",
    "0503": "신규", "0606": "신규", "0607": "신규", "0615": "신규", "0620": "신규", "0609": "신규", "0624": "신규",
    "0701": "신규", "0702": "신규", "0705": "신규", "0704": "신규", "0703": "신규", "0713": "신규", "0712": "신규",
    "0902": "신규", "1001": "신규", "1104": "신규", "1106": "신규", "1207": "신규",
    "1311": "신규", "1314": "신규", "1305": "신규", "1407": "신규", "1409": "신규", "1408": "신규",
    "1602": "신규", "1603": "신규", "1601": "신규", "1801": "신규",
}

if __name__ == "__main__":
    df = pd.concat([pd.read_csv(f, dtype=str) for f in glob.glob(str(DATA / "daily" / "*.csv"))], ignore_index=True)
    print("일수", df.date.nunique(), "행", len(df), "단위", df.unit_nm.value_counts().head(5).to_dict())
    df = df[df.unit_nm == "kg"]
    for c in ("records", "qty", "amount"):
        df[c] = df[c].astype(float)
    df["date"] = pd.to_datetime(df.date)
    df["item"] = df.gds_lclsf_cd + df.gds_mclsf_cd
    df["week"] = df.date.dt.to_period("W-SUN").dt.start_time
    items = json.load(open(REPO / "backend" / "codes" / "fixtures" / "items.json", encoding="utf-8"))
    names = {i["fields"]["at_code"]: i["fields"]["name"] for i in items}

    w = df.groupby(["whsl_mrkt_cd", "item", "week"]).agg(records=("records", "sum"), days=("date", "nunique"), qty=("qty", "sum")).reset_index()
    p = w.groupby(["whsl_mrkt_cd", "item"]).agg(weeks=("week", "nunique"), rec_med=("records", "median"), days_med=("days", "median")).reset_index()
    nweeks = w.week.nunique()
    p["tier"] = "C"   # 등급 기준은 coverage.py와 같다
    p.loc[(p.weeks >= 13) & (p.weeks < 50) & (p.rec_med >= 77), "tier"] = "S"
    p.loc[(p.weeks >= 50) & (p.rec_med >= 20), "tier"] = "B"
    p.loc[(p.weeks >= 50) & (p.rec_med >= 77), "tier"] = "A"
    # 운영 학습 기준에 가까운 것: 주의 80% 이상 거래 + 주당 거래일 중앙값 4일 이상
    p["ops"] = (p.weeks >= 0.8 * nweeks) & (p.days_med >= 4)

    tot = df.groupby("item").agg(qty=("qty", "sum"), amount=("amount", "sum"))
    g = p.groupby("item").agg(A=("tier", lambda s: (s == "A").sum()), B=("tier", lambda s: (s == "B").sum()),
                              S=("tier", lambda s: (s == "S").sum()), ops=("ops", "sum"), mkts=("tier", "size")).join(tot)
    g["name"] = g.index.map(names)
    g["ton"] = (g.qty / 1000).round(0)
    g["won_kg"] = (g.amount / g.qty).round(0)
    g["grp"] = g.index.map(STORABLE)
    print("주", nweeks, "품목", len(g), "미등록 품목", int(g.name.isna().sum()))
    cols = ["name", "grp", "ops", "A", "B", "S", "mkts", "ton", "won_kg"]
    print("\n== 저장성 후보")
    print(g[g.grp.notna()].sort_values("ops", ascending=False)[cols].to_string())
    print("\n== 저장성 목록에 없지만 운영 기준 시장 5곳 이상 (단기 예측 후보)")
    print(g[g.grp.isna() & (g.ops >= 5)].sort_values("ops", ascending=False)[cols].to_string())
    print("\n없는 코드:", [c for c in STORABLE if c not in g.index])

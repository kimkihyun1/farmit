"""[K63] 후보 품목 선별 검증: run_oof.py market(공통 피처)과 같은 방법인데 h별 지표를 따로 남겨
4주 기준(h1~h4 평균)과 단기 기준(h1~h2 평균)을 한 번에 본다.

사용: python screen.py <코드> [코드 ...]      (품목당 2~5분)
  코드가 data/items/ 에 있으면 그 파일을, 없으면 data/sub/ (collect_screen.py)에서 상품 정의를 적용해 읽는다.
  상품 정의: PRODUCTS 에 있으면 그 규칙, 없으면 "국산만"(소분류에 '수입'이 없고 산지가 외국이 아님).
결과: data/results/screen_<코드>.json
"""
import glob
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

import dataset as E
from common import DATA, RESULTS
from farmit_ml.metrics import nmae

warnings.filterwarnings("ignore")
MODELS = ["rf", "lgbm", "xgb"]
BASE = sum(E.GROUPS.values(), [])
YEARS = (2021, 2022, 2023, 2024)
HS = {"h4": (1, 2, 3, 4), "h2": (1, 2)}          # 4주 기준, 단기 기준
SIDO = r"^(서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|충청|전라|경상)"
# 코드 → (aT 코드, 소분류 조건). 조건은 소분류 이름 Series → bool
PRODUCTS = {
    "0902P": ("0902", lambda s: s.str.contains("단호박|늙은|밤호박")),
    "0902A": ("0902", lambda s: s == "애호박"),
    "0902Z": ("0902", lambda s: s == "쥬키니호박"),
    "0603S": ("0603", lambda s: s.str.contains("샤인")),
    "0603C": ("0603", lambda s: s == "캠벨얼리"),
    "1001N": ("1001", lambda s: ~s.str.contains("쌈배추|절임")),
}


def load_sub(code: str) -> pd.DataFrame:
    base, keep = PRODUCTS.get(code, (code, None))
    fs = sorted(glob.glob(str(DATA / "sub" / f"{base}_*.csv")))
    d = pd.concat([pd.read_csv(f, dtype={"whsl_mrkt_cd": str, "sclsf": str, "origin": str}) for f in fs
                   if Path(f).stat().st_size > 80], ignore_index=True)
    d[["sclsf", "origin"]] = d[["sclsf", "origin"]].fillna("")
    dom = ~d.sclsf.str.contains("수입") & (d.origin.str.contains(SIDO) | (d.origin == ""))
    if keep is not None:
        dom &= keep(d.sclsf)
    d = d[dom].groupby(["date", "whsl_mrkt_cd", "whsl_mrkt_nm", "main"], as_index=False)[["records", "qty", "amount"]].sum()
    d["date"] = pd.to_datetime(d["date"])
    d["main"] = d["main"].astype(str) == "True"
    return d


# dataset.py는 그대로 두고 읽는 곳만 바꾼다 (E.build → weekly → load_daily)
_orig_load = E.load_daily
E.load_daily = lambda code: _orig_load(code) if glob.glob(str(DATA / "items" / f"{code}_*.csv")) else load_sub(code)


def scores(d, P, base):
    """h별 (모델 NMAE, 기준선 NMAE)."""
    return {h: (nmae(d[f"target_h{h}"], P[:, h - 1]), nmae(d[f"target_h{h}"], d[base])) for h in E.H}


def avg(sc, hs, i):
    return float(np.mean([sc[h][i] for h in hs]))


def run(code):
    df = E.build(code)
    sel = E.pick_markets(df)
    df = df[df.whsl_mrkt_cd.isin(sel[sel.use].whsl_mrkt_cd)].reset_index(drop=True)
    if df.whsl_mrkt_cd.nunique() == 0:
        return {"code": code, "train_markets": 0}
    parts, preds = [], []
    for y in YEARS:   # 연도별 확장 윈도우 (run_oof.oof 와 같다)
        trn = df[df.target_week_h4 <= f"{y - 1}-12-31"]
        val = df[(df.week >= f"{y}-01-01") & (df.target_week_h4 <= f"{y}-12-31")]
        preds.append(E.predict(MODELS, BASE, trn, val)); parts.append(val.assign(fold=y))
    V, P = pd.concat(parts, ignore_index=True), np.vstack(preds)
    dev = df[df.target_week_h4 <= "2024-12-31"]; te = df[df.week >= E.TEST_START].reset_index(drop=True)
    PT = E.predict(MODELS, BASE, dev, te)

    out = {"code": code, "train_markets": int(df.whsl_mrkt_cd.nunique()), "rows": len(df)}
    for tag, hs in HS.items():
        mk = []
        for k, g in V.groupby("whsl_mrkt_cd"):
            yr = {b: [scores(gy, P[gy.index.values], b) for _, gy in g.groupby("fold")] for b in ("price_kg", "price_ma4")}
            bname = min(yr, key=lambda b: np.mean([avg(s, hs, 1) for s in yr[b]]))   # 그 시장 OOF에서 나은 기준선
            ys = yr[bname]
            m, b = np.mean([avg(s, hs, 0) for s in ys]), np.mean([avg(s, hs, 1) for s in ys])
            wins = sum(avg(s, hs, 0) < avg(s, hs, 1) for s in ys)
            row = {"mkt": k, "name": g.market_nm.iloc[0], "oof": m, "oof_base": b, "years": len(ys), "wins": wins,
                   "eligible": bool(wins >= (3 if len(ys) >= 4 else len(ys)))}
            gt = te[te.whsl_mrkt_cd == k]
            if len(gt):
                st = scores(gt, PT[gt.index.values], bname)
                row["test"], row["test_base"] = avg(st, hs, 0), avg(st, hs, 1)
            mk.append(row)
        t = pd.DataFrame(mk)
        e = t[t.eligible & t.test.notna()] if "test" in t else t.iloc[:0]
        oy = [float(np.mean([nmae(g[f"target_h{h}"], P[g.index.values][:, h - 1]) for h in hs])) for _, g in V.groupby("fold")]
        allb = float(np.mean([nmae(te[f"target_h{h}"], te.price_kg) for h in hs])) if len(te) else None
        allm = float(np.mean([nmae(te[f"target_h{h}"], PT[:, h - 1]) for h in hs])) if len(te) else None
        out[tag] = {"oof": float(np.mean(oy)), "oof_years": oy, "test": allm, "test_b1": allb,
                    "eligible": int(t.eligible.sum()), "markets": len(t),
                    "elig_test_wins": int((e.test < e.test_base).sum()), "elig_tested": len(e),
                    "elig_gain_med": float((1 - e.test / e.test_base).median()) if len(e) else None,
                    "by_market": mk}
    return out


if __name__ == "__main__":
    for code in sys.argv[1:]:
        try:
            r = run(code)
        except Exception as ex:  # noqa: BLE001  한 품목이 실패해도 나머지는 돈다
            print(f"{code} 실패: {type(ex).__name__} {ex}", flush=True); continue
        (RESULTS / f"screen_{code}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        if not r["train_markets"]:
            print(f"{code} 학습 시장 0곳", flush=True); continue
        for tag in HS:
            s = r[tag]
            print(f"{code} {tag}: 학습 {r['train_markets']}곳 OOF {s['oof']:.3f} {np.round(s['oof_years'], 3).tolist()} "
                  f"테스트 {s['test']:.3f} (B1 {s['test_b1']:.3f}) 노출 {s['eligible']}/{s['markets']} "
                  f"테스트 승 {s['elig_test_wins']}/{s['elig_tested']} 개선 중앙값 {s['elig_gain_med']}", flush=True)

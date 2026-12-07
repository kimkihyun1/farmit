"""[K63] 후보 품목 × 월 단위 전국 aT 정산을 (날짜, 시장, 등급 포함 여부, 소분류, 산지 첫 낱말) 합계로 저장한다.

collect_items.py와 같은 가격 규칙(kg 단위, 등외·하·5등 이하는 main=False)이고, 다른 점은
  - 소분류·산지를 남겨 나중에 API를 다시 부르지 않고 상품 정의(국산만, 단호박만 등)를 바꿀 수 있다
  - 이상치(중앙값의 1/5~5배 밖)를 품목·월이 아니라 품목·월·소분류 중앙값으로 거른다 (섞인 상품 대비)
  - 호출 예산을 넘기 전에 멈춘다. 이미 받은 파일은 건너뛰므로 다음 날 같은 명령으로 이어 받는다

사용: python collect_screen.py 2018-01-01 2026-11-29 <호출 예산> <코드,코드,...>
      예) python collect_screen.py 2018-01-01 2026-11-29 3000 0803,0804   (품목당 100~450회 호출)
결과: data/sub/{코드}_{YYYY-MM}.csv
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import common
from common import ALL_MARKETS, DATA, at_fetch

EXCL = {"등외", "하", "5등", "6등", "7등", "8등", "9등"}
OUT = DATA / "sub"; OUT.mkdir(exist_ok=True)
COLS = ["date", "whsl_mrkt_cd", "whsl_mrkt_nm", "main", "sclsf", "origin", "records", "qty", "amount"]


def one(job):
    item, m0 = job
    END, BUDGET = pd.Timestamp(sys.argv[2]), int(sys.argv[3])
    f = OUT / f"{item}_{m0:%Y-%m}.csv"
    if f.exists() or common.CALLS >= BUDGET:
        return
    m1 = min(m0 + pd.offsets.MonthEnd(0), END)
    for i in range(4):   # aT 서버가 가끔 SERVICETIMEOUT_ERROR를 준다 → 잠깐 쉬고 다시
        try:
            rows, total = at_fetch({"cond[trd_clcln_ymd::GTE]": f"{m0:%Y-%m-%d}", "cond[trd_clcln_ymd::LTE]": f"{m1:%Y-%m-%d}",
                                    "cond[gds_lclsf_cd::EQ]": item[:2], "cond[gds_mclsf_cd::EQ]": item[2:], **ALL_MARKETS})
            break
        except RuntimeError:
            if i == 3:
                raise
            time.sleep(20 * (i + 1))
    if len(rows) != total:
        raise RuntimeError(f"{job} {len(rows)} != {total}")
    d = pd.DataFrame(rows)
    if not d.empty:
        d = d[d.unit_nm == "kg"].copy()
        d["qty"], d["amount"] = d.unit_tot_qty.astype(float), d.totprc.astype(float)
        d = d[(d.qty > 0) & (d.amount > 0)]
    if d.empty:
        pd.DataFrame(columns=COLS).to_csv(f, index=False); return
    d["sclsf"] = d.gds_sclsf_nm.fillna("").astype(str)
    d["origin"] = d.plor_nm.fillna("").astype(str).str.split().str[0].fillna("")
    p = d.amount / d.qty
    med = p.groupby(d.sclsf).transform("median")
    d = d[p.between(med / 5, med * 5)]
    d["main"] = ~d.grd_nm.isin(EXCL)
    g = d.groupby(["trd_clcln_ymd", "whsl_mrkt_cd", "whsl_mrkt_nm", "main", "sclsf", "origin"]).agg(
        records=("qty", "size"), qty=("qty", "sum"), amount=("amount", "sum")).reset_index().rename(columns={"trd_clcln_ymd": "date"})
    g.to_csv(f, index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    months = pd.date_range(sys.argv[1], sys.argv[2], freq="MS")
    for item in sys.argv[4].split(","):
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(one, [(item, m) for m in months]))
        done = sum((OUT / f"{item}_{m:%Y-%m}.csv").exists() for m in months)
        print(f"{item} {done}/{len(months)}개월 calls={common.CALLS}", flush=True)
        if common.CALLS >= int(sys.argv[3]):
            print("예산에 닿아 멈춤", flush=True); break
    print("done calls", common.CALLS, flush=True)

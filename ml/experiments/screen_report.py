"""[K63] data/results/screen_*.json을 한 표로 출력한다 (docs/ml.md 7.12 표의 원본).

사용: python screen_report.py
"""
import glob
import io
import json
import sys
from pathlib import Path

from common import REPO, RESULTS

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")   # Windows 콘솔(cp949)에서 한글이 깨지지 않게
SUF = {"D": "", "P": "(단호박)", "A": "(애호박)", "Z": "(쥬키니)", "S": "(샤인)", "C": "(캠벨)", "N": "(쌈·절임 제외)"}   # 코드 5번째 글자

if __name__ == "__main__":
    items = json.load(open(REPO / "backend" / "codes" / "fixtures" / "items.json", encoding="utf-8"))
    names = {i["fields"]["at_code"]: i["fields"]["name"] for i in items}
    print("코드 | 품목 | 기준 | 학습 | OOF | 테스트 | 기준선 | 노출 | 테스트 승 | 개선")
    for f in sorted(glob.glob(str(RESULTS / "screen_*.json"))):
        r = json.loads(Path(f).read_text(encoding="utf-8")); c = r["code"]
        nm = names.get(c[:4], c) + SUF.get(c[4:], "")
        if not r["train_markets"]:
            print(f"{c} | {nm} | - | 0"); continue
        for tag in ("h4", "h2"):
            s = r[tag]; g = s["elig_gain_med"]
            print(f"{c} | {nm} | {tag} | {r['train_markets']} | {s['oof']:.3f} | {s['test']:.3f} | {s['test_b1']:.3f} | "
                  f"{s['eligible']}/{s['markets']} | {s['elig_test_wins']}/{s['elig_tested']} | {'' if g is None else f'{g * 100:+.0f}%'}")

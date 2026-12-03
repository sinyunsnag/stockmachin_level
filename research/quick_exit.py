"""반등 오면 빨리 먹고 빠지기: 목표 수익률 × 최대 보유 기간 조합 비교.

  대상: 바닥권 필터 통과 + 움직임 점수 상위 30% (2005~2025)
  규칙: 다음 날 시가 진입 → 장중 고가가 목표가에 닿으면 그 가격에 매도, 최대 보유 기간이 지나면 종가에 매도.
  연 환산: 돈이 빨리 돌수록 같은 돈으로 여러 번 굴릴 수 있다 → (평균 수익 / 평균 보유일) × 252 (복리 아닌 단순 환산)
  비용: 왕복 0.3%.

  python -m research.quick_exit
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from whale.bottom import FACTORS

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
COST = 0.003
TARGETS = (0.10, 0.15, 0.20, 0.30, 0.50)
HOLDS = (21, 63, 126, 252)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    df = pd.read_pickle(OUT / "reversal.pkl")
    df = df[df.date <= "2025-11-30"].copy()
    g = df.groupby("date")
    df["ms"] = pd.concat([g[c].rank(pct=True) if s > 0 else 1 - g[c].rank(pct=True) for c, s in FACTORS.items()],
                         axis=1).mean(axis=1)
    df["q"] = df.groupby("date")["ms"].rank(pct=True)
    df = df[df.q > 0.7]
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    cal = data["SPY"].index
    spy = data["SPY"]
    rows = []
    for t, x in df.groupby("ticker"):
        px = data[t].reindex(cal)
        o, h, c = px["Open"].to_numpy(), px["High"].to_numpy(), px["Close"].to_numpy()
        for d, st, q in zip(x.date, x.state, x.q):
            gi = cal.get_loc(d)
            if gi + 253 >= len(cal) or not np.isfinite(o[gi + 1]):
                continue
            e = o[gi + 1]
            hh, cc = h[gi + 1: gi + 253].copy(), c[gi + 1: gi + 253].copy()
            fin = np.flatnonzero(np.isfinite(cc))
            if not len(fin):
                continue
            if fin[-1] < len(cc) - 1:                       # 상폐: 마지막 종가로 고정
                cc[fin[-1] + 1:] = cc[fin[-1]]
                hh[fin[-1] + 1:] = cc[fin[-1]]
            cc = pd.Series(cc).ffill().to_numpy()
            hh = np.where(np.isfinite(hh), hh, cc)
            up = hh / e - 1
            rec = dict(state=st, top10=q > 0.9, date=d)
            for tg in TARGETS:
                hit = np.flatnonzero(up >= tg)
                for hd in HOLDS:
                    if len(hit) and hit[0] < hd:
                        k, r = hit[0], tg
                    else:
                        k, r = hd - 1, cc[hd - 1] / e - 1
                    rec[(tg, hd)] = (r - COST, k + 1)
            for hd in HOLDS:
                rec[("spy", hd)] = spy["Close"].iat[gi + hd] / spy["Open"].iat[gi + 1] - 1
            rows.append(rec)
    r = pd.DataFrame(rows)

    def table(x: pd.DataFrame, title: str) -> None:
        print(f"\n[{title}] {len(x):,}건 — 칸: 연 환산 수익 (평균 수익 · 승률 · 평균 보유일 · 목표 도달률)")
        print(f"{'목표 \\ 최대 보유':<14}" + "".join(f"{f'{hd // 21}개월':>36}" for hd in HOLDS))
        for tg in TARGETS:
            cells = []
            for hd in HOLDS:
                v = x[(tg, hd)]
                ret = np.array([a for a, _ in v]); days = np.array([b for _, b in v])
                ann = ret.mean() / days.mean() * 252
                hitp = (np.isclose(ret, tg - COST)).mean()
                cells.append(f"{ann:+6.0%} ({ret.mean():+5.1%}·{(ret > 0).mean():3.0%}·{days.mean():3.0f}일·{hitp:3.0%})")
            print(f"{f'+{tg:.0%}':<14}" + "".join(f"{c:>36}" for c in cells))
        spy_ann = np.mean([x[("spy", hd)].mean() / hd * 252 for hd in HOLDS])
        print(f"  같은 시기 SPY 그냥 보유 연 환산 약 {spy_ann:+.0%}")

    table(r, "움직임 상위 30%, 전체 시기")
    for st in ["상승 지속", "하락 추세", "상승 전환 직후"]:
        table(r[r.state == st], f"시장: {st}")

    # 기간별 안정성: 가장 좋은 조합 몇 개
    print("\n[구간별 연 환산] 2005-09 / 2010-14 / 2015-19 / 2020-25")
    for tg, hd in [(0.10, 21), (0.15, 63), (0.20, 63), (0.30, 126), (0.50, 252)]:
        vals = []
        for a, b in [("2005", "2009"), ("2010", "2014"), ("2015", "2019"), ("2020", "2025")]:
            x = r[(r.date >= a) & (r.date <= f"{b}-12-31")][(tg, hd)]
            ret = np.array([p for p, _ in x]); days = np.array([q for _, q in x])
            vals.append(ret.mean() / days.mean() * 252)
        print(f"  +{tg:.0%} / 최대 {hd // 21}개월: " + " · ".join(f"{v:+.0%}" for v in vals))


if __name__ == "__main__":
    main()

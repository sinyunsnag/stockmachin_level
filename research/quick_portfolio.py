"""빨리 먹고 빠지기를 실제 계좌처럼: 자금 N칸, 칸이 비면 다음 신호일의 움직임 상위 종목(보유 중 제외)을 산다.

  python -m research.quick_portfolio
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


def run(sig, px, cal, pos, target, hold, slots=5, start=None, end=None, regime=None):
    dates = [d for d in sorted(pos) if (start is None or d >= start) and (end is None or d <= end)]
    by = {d: g for d, g in sig.groupby("date")}
    cash = [1.0 / slots] * slots
    open_ = [None] * slots                       # (ticker, entry, entry_gi, exit_gi, exit_ret)
    curve = []
    for d in dates:
        gi = pos[d]
        for j in range(slots):                   # 청산
            if open_[j] and gi >= open_[j][3]:
                cash[j] *= 1 + open_[j][4] - COST
                open_[j] = None
        g = by.get(d)
        if g is not None and (regime is None or g.state.iat[0] in regime):
            held = {p[0] for p in open_ if p}
            cands = [t for t in g.sort_values("q", ascending=False).ticker if t not in held]
            for j in range(slots):
                if open_[j] is None and cands and gi + 1 < len(cal):
                    t = cands.pop(0)
                    o, h, c = px[t]
                    e = o[gi + 1]
                    if not np.isfinite(e):
                        continue
                    end_i = min(gi + hold, len(cal) - 1)
                    hh = h[gi + 1:end_i + 1]
                    hit = np.flatnonzero(np.nan_to_num(hh, nan=0) >= e * (1 + target))
                    if len(hit):
                        xi, r = gi + 1 + hit[0], target
                    else:
                        cc = c[gi + 1:end_i + 1]
                        fin = cc[np.isfinite(cc)]
                        xi, r = end_i, (fin[-1] / e - 1) if len(fin) else 0.0
                    open_[j] = (t, e, gi, xi, r)
        # 평가: 보유 종목은 현재 종가
        val = 0.0
        for j in range(slots):
            if open_[j]:
                t, e, egi, xi, r = open_[j]
                cc = px[t][2][egi + 1:gi + 1]
                fin = cc[np.isfinite(cc)]
                val += cash[j] * (fin[-1] / e if len(fin) else 1.0)
            else:
                val += cash[j]
        curve.append((d, val))
    return pd.Series(dict(curve))


def stats(s, spy):
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    sp = spy.reindex(s.index, method="ffill")
    return dict(cagr=s.iat[-1] ** (1 / yrs) - 1, mdd=(s / s.cummax() - 1).min(),
                spy=(sp.iat[-1] / sp.iat[0]) ** (1 / yrs) - 1, spy_mdd=(sp / sp.cummax() - 1).min())


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    df = pd.read_pickle(OUT / "reversal.pkl")
    g = df.groupby("date")
    df["q"] = pd.concat([g[c].rank(pct=True) if s > 0 else 1 - g[c].rank(pct=True) for c, s in FACTORS.items()],
                        axis=1).mean(axis=1)
    df["q"] = df.groupby("date")["q"].rank(pct=True)
    sig = df[df.q > 0.7]
    data = pickle.load(open(OUT / "prices.pkl", "rb"))
    cal = data["SPY"].index
    px = {t: tuple(data[t].reindex(cal)[k].to_numpy() for k in ("Open", "High", "Close")) for t in sig.ticker.unique()}
    pos = {d: cal.get_loc(d) for d in sig.date.unique()}
    spy = data["SPY"]["Close"]
    print(f"{'규칙 (5칸, 2005~2026)':<34}{'연수익':>8}{'최대낙폭':>9}{'SPY 연':>8}{'SPY 낙폭':>9}   구간별 연수익 (05-09 / 10-14 / 15-19 / 20-26) vs SPY")
    for target, hold, regime, lab in [
        (0.10, 21, None, "+10% / 최대 1개월"), (0.15, 63, None, "+15% / 최대 3개월"), (0.20, 63, None, "+20% / 최대 3개월"),
        (0.30, 126, None, "+30% / 최대 6개월"), (0.50, 252, None, "+50% / 최대 12개월"),
        (0.20, 63, {"하락 추세", "상승 전환 직후"}, "+20%/3개월 · 하락·전환기에만 신규 매수"),
        (0.50, 252, {"하락 추세", "상승 전환 직후"}, "+50%/12개월 · 하락·전환기에만"),
    ]:
        s = run(sig, px, cal, pos, target, hold, regime=regime)
        st = stats(s, spy)
        per = []
        for a, b in [("2005", "2009"), ("2010", "2014"), ("2015", "2019"), ("2020", "2026")]:
            x = s.loc[a:f"{b}-12-31"] / s.loc[a:f"{b}-12-31"].iat[0]
            x2 = stats(x, spy)
            per.append(f"{x2['cagr']:+.0%}/{x2['spy']:+.0%}")
        print(f"{lab:<34}{st['cagr']:>+8.1%}{st['mdd']:>9.0%}{st['spy']:>+8.1%}{st['spy_mdd']:>9.0%}   " + "  ".join(per))


if __name__ == "__main__":
    main()

"""진 거래 끊는 방식 비교 — 실제 계좌처럼 자금 5칸으로 20년 운용.

  익절: +15% / 3개월, +20% / 3개월, +30% / 6개월
  손절:
    없음
    고정 손절 -10% / -15% / -20%        (종가가 선 아래 → 다음 날 시가 매도)
    시간 손절 10일 / 20일               (그날까지 진입가 위로 못 올라오면 종가 매도)
    고정 -15% + 시간 20일
    시장 손절                            (시장 신호가 '하락 추세'인 달에는 신규 매수 안 하고 보유분도 월초 시가 매도)
  비용: 왕복 0.3%.

  python -m research.stop_grid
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
PERIODS = [("2005", "2009"), ("2010", "2014"), ("2015", "2019"), ("2020", "2026")]


def exit_path(o, h, c, gi, e, target, hold, stop, tstop, bad_days):
    """진입(gi+1 시가) 이후 청산 위치와 수익률."""
    n = len(c)
    end = min(gi + hold, n - 1)
    for k in range(gi + 1, end + 1):
        if bad_days is not None and bad_days[k] and k > gi + 1:          # 시장 손절: 하락 추세 달 첫 거래일 시가
            if np.isfinite(o[k]):
                return k, o[k] / e - 1
        if not np.isfinite(c[k]):
            continue
        if np.isfinite(o[k]) and k > gi + 1 and o[k] >= e * (1 + target):
            return k, o[k] / e - 1
        if np.isfinite(h[k]) and h[k] >= e * (1 + target):
            return k, target
        if stop is not None and c[k] <= e * (1 - stop) and k + 1 <= n - 1 and np.isfinite(o[k + 1]):
            return k + 1, o[k + 1] / e - 1
        if tstop is not None and k - gi == tstop and c[k] < e:
            return k, c[k] / e - 1
    fin = c[gi + 1:end + 1]
    fin = fin[np.isfinite(fin)]
    return end, (fin[-1] / e - 1) if len(fin) else 0.0


def run(sig, px, cal, pos, target, hold, stop=None, tstop=None, market=None, slots=5):
    by = {d: g for d, g in sig.groupby("date")}
    cash = [1.0 / slots] * slots
    open_ = [None] * slots
    curve, trades = [], []
    for d in sorted(pos):
        gi = pos[d]
        for j in range(slots):
            if open_[j] and gi >= open_[j][3]:
                cash[j] *= 1 + open_[j][4] - COST
                trades.append(open_[j][4] - COST)
                open_[j] = None
        g = by[d]
        if market is None or not market[gi]:
            held = {p[0] for p in open_ if p}
            cands = [t for t in g.ticker if t not in held]
            for j in range(slots):
                if open_[j] is None and cands and gi + 2 < len(cal):
                    t = cands.pop(0)
                    o, h, c = px[t]
                    e = o[gi + 1]
                    if not np.isfinite(e) or e <= 0:
                        continue
                    xi, r = exit_path(o, h, c, gi, e, target, hold, stop, tstop, market)
                    open_[j] = (t, e, gi, xi, r)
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
    return pd.Series(dict(curve)), np.array(trades)


def cagr(s):
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    return (s.iat[-1] / s.iat[0]) ** (1 / yrs) - 1


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    df = pd.read_pickle(OUT / "reversal.pkl")
    g = df.groupby("date")
    df["q"] = pd.concat([g[c].rank(pct=True) if s > 0 else 1 - g[c].rank(pct=True) for c, s in FACTORS.items()],
                        axis=1).mean(axis=1)
    df["q"] = df.groupby("date")["q"].rank(pct=True)
    sig = df[df.q > 0.7].sort_values(["date", "q"], ascending=[True, False])
    data = pickle.load(open(OUT / "prices.pkl", "rb"))
    cal = data["SPY"].index
    px = {t: tuple(data[t].reindex(cal)[k].to_numpy() for k in ("Open", "High", "Close")) for t in sig.ticker.unique()}
    pos = {d: cal.get_loc(d) for d in sig.date.unique()}
    # 시장 하락 추세 달 (직전 월말 신호 기준) → 일별 플래그
    from whale.timing import monthly, rules
    mkt, rf = monthly()
    inv = rules(mkt, rf)["둘 다 하락 시 현금 (기본)"]
    m_prev = pd.Series(inv.to_numpy(), index=inv.index.to_period("M") + 1)
    market = ~pd.Series(m_prev.reindex(cal.to_period("M")).to_numpy(), index=cal).fillna(True).astype(bool).to_numpy()
    spy = data["SPY"]["Close"].reindex(sorted(pos))
    spy_dd = (spy / spy.cummax() - 1).min()
    print(f"SPY 그냥 보유: 연 {cagr(spy):+.1%} · 최대낙폭 {spy_dd:.0%} · 구간별 "
          + " / ".join(f"{cagr(spy.loc[a:f'{b}-12-31']):+.0%}" for a, b in PERIODS))
    stops = [("손절 없음", None, None, None), ("고정 -10%", 0.10, None, None), ("고정 -15%", 0.15, None, None),
             ("고정 -20%", 0.20, None, None), ("시간 10일", None, 10, None), ("시간 20일", None, 20, None),
             ("-15% + 시간 20일", 0.15, 20, None), ("시장 손절", None, None, market),
             ("시장 손절 + -15%", 0.15, None, market), ("시장 + -15% + 20일", 0.15, 20, market)]
    for target, hold in [(0.15, 63), (0.20, 63), (0.30, 126)]:
        print(f"\n[익절 +{target:.0%} / 최대 {hold // 21}개월] 5칸 계좌, 2005~2026")
        print(f"{'손절 방식':<20}{'연수익':>8}{'최대낙폭':>9}{'승률':>6}{'평균 손실':>10}{'최악 거래':>10}   구간별 연수익")
        for lab, st, ts, mk in stops:
            s, tr = run(sig, px, cal, pos, target, hold, st, ts, mk)
            per = " / ".join(f"{cagr(s.loc[a:f'{b}-12-31']):+.0%}" for a, b in PERIODS)
            print(f"{lab:<20}{cagr(s):>+8.1%}{(s / s.cummax() - 1).min():>9.0%}{(tr > 0).mean():>6.0%}"
                  f"{tr[tr < 0].mean():>+10.1%}{tr.min():>+10.0%}   {per}")


if __name__ == "__main__":
    main()

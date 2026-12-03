"""실적 발표 후 주가 흐름(PEAD) 검증.

사건별 변수 (모두 발표 반응일 종가까지의 정보)
  sue    : (실제 EPS − 예상 EPS) / 발표 전일 주가       — 실적 서프라이즈
  ear    : 발표 반응일 수익률 − 같은 날 SPY 수익률        — 시장의 첫 반응
  volx   : 반응일 거래량 / 직전 50일 평균
반응일: 장 시작 전 발표면 당일, 그 외에는 다음 거래일. 진입은 반응일 '다음 날' 시가.

  python -m research.pead
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research import factor_test as ft

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
WINDOW_DAYS = 92          # 발표 후 약 63거래일 동안 '최근 실적'으로 본다


def events() -> pd.DataFrame:
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    earn = pd.read_pickle(OUT / "earnings.pkl").dropna(subset=["est", "actual"])
    spy_ret = data["SPY"]["Close"].pct_change()
    rows = []
    for t, g in earn.groupby("ticker"):
        df = data.get(t)
        if df is None or len(df) < 100:
            continue
        idx = df.index
        c, o, v = df["Close"].to_numpy(), df["Open"].to_numpy(), df["Volume"].to_numpy()
        v50 = df["Volume"].rolling(50, min_periods=30).mean().shift(1).to_numpy()
        for when, est, actual in zip(g["when"], g["est"], g["actual"]):
            day = pd.Timestamp(when.date())
            before_open = when.hour < 9 or (when.hour == 9 and when.minute < 30)
            i = idx.searchsorted(day, side="left" if before_open else "right")   # 반응일 위치
            if i < 60 or i >= len(idx) or (idx[i] - day).days > 5:
                continue
            prev = c[i - 1]
            rows.append((t, idx[i], (actual - est) / prev, c[i] / prev - 1 - spy_ret.get(idx[i], 0.0),
                         v[i] / v50[i] if v50[i] > 0 else np.nan, c[i - 1] / c[i - 60] - 1))
    return pd.DataFrame(rows, columns=["ticker", "rday", "sue", "ear", "volx", "pre60"]).sort_values("rday")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ev = events()
    ev.to_pickle(OUT / "earn_events.pkl")
    print(f"실적 사건 {len(ev):,}건 · {ev.rday.min():%Y-%m}~{ev.rday.max():%Y-%m} · 종목 {ev.ticker.nunique():,}")

    p = pd.read_pickle(OUT / "panel.pkl").sort_values("date")
    p["date"] = p["date"].astype("datetime64[ns]")
    ev["rday"] = ev["rday"].astype("datetime64[ns]")
    # 신호일 '전날'까지 반응일이 끝난 사건만 붙인다 (반응일 종가 확인 후 다음 날 시가 진입과 같은 효과)
    p = pd.merge_asof(p, ev, left_on="date", right_on="rday", by="ticker",
                      tolerance=pd.Timedelta(days=WINDOW_DAYS), allow_exact_matches=True)
    p["age"] = (p["date"] - p["rday"]).dt.days
    p["sue_ear"] = (p.groupby("date")["sue"].rank(pct=True) + p.groupby("date")["ear"].rank(pct=True)) / 2
    p["ear_vol"] = p["ear"] * np.log1p(p["volx"].clip(0, 20))
    fresh = p["age"] <= 30
    p["ear_fresh"] = p["ear"].where(fresh)
    p["sue_ear_fresh"] = p["sue_ear"].where(fresh)
    p.to_pickle(OUT / "panel_e.pkl")
    print(f"패널 중 최근 실적이 붙은 비율 {p.sue.notna().mean():.0%} · 30일 이내 {fresh.mean():.0%}")

    extra = [("sue", "실적 서프라이즈", +1), ("ear", "발표일 주가 반응", +1), ("sue_ear", "서프라이즈+반응", +1),
             ("ear_vol", "반응×거래량", +1), ("ear_fresh", "반응(30일 이내만)", +1),
             ("sue_ear_fresh", "서프+반응(30일 이내)", +1)]
    ft.FACTORS[:] = extra
    ft.SIGN.update({c: s for c, _, s in extra})
    for hold in (21, 63):
        ft.factor_table(p, hold)

    print(f"\n[전략 시뮬레이션] 상위 20종목 동일비중, 21거래일마다 교체, 왕복 비용 {ft.COST:.1%} 차감")
    print(f"{'전략':<28}{'연수익':>8}{'SPY':>8}{'변동성':>8}{'최대낙폭':>9}{'SPY낙폭':>9}{'t값':>6}{'회전율':>7}  구간별 연환산 초과수익")
    strats = {"발표일 반응": ["ear"], "서프라이즈+반응": ["sue", "ear"], "반응(30일 이내)": ["ear_fresh"],
              "서프+반응(30일 이내)": ["sue_ear_fresh"], "서프+반응+모멘텀": ["sue", "ear", "mom_12_1"],
              "서프+반응+저변동": ["sue", "ear", "vol126"]}
    ft.SIGN.update({"mom_12_1": 1, "vol126": -1})
    out = {}
    for name, cols in strats.items():
        for trend in (False, True):
            s = ft.simulate(p, cols, 20, trend)
            st, sp = ft.stats(s.ret), ft.stats(s.spy)
            ex = s.ret - s.spy
            t = ex.mean() / ex.std() * np.sqrt(len(ex))
            per = [ft.stats(s.loc[a:b].ret)["cagr"] - ft.stats(s.loc[a:b].spy)["cagr"] for _, a, b in ft.PERIODS]
            label = name + (" +추세" if trend else "")
            out[label] = s
            print(f"{label:<28}{st['cagr']:>+8.1%}{sp['cagr']:>+8.1%}{st['vol']:>8.1%}{st['mdd']:>9.1%}{sp['mdd']:>9.1%}"
                  f"{t:>6.2f}{s.turnover.mean():>7.0%}  " + " ".join(f"{v:+.1%}" for v in per)
                  + f"  (이긴 구간 {sum(v > 0 for v in per)}/4)")
    pd.to_pickle(out, OUT / "pead_returns.pkl")


if __name__ == "__main__":
    main()

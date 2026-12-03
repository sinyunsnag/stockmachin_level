"""전체 유니버스(바닥권 제한 없음) 요인 패널: 21거래일마다 모든 종목의 요인 값과 이후 수익률.

  * 유니버스: 그 시점의 S&P 500/400/600 구성 종목 + 가격 $5 이상 + 50일 평균 거래대금 $5M 이상
  * 진입: 신호일 다음 거래일 시가. 종료: 21 / 63 거래일 뒤 종가. 시세가 끊기면 마지막 종가로 청산.
  * 요인은 모두 신호일까지의 정보만 사용. 재무는 회계연도 종료 + 90일 이후에만 사용.

  python -m research.factor_panel     # data/long/panel.pkl
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research.fundamentals import attach as attach_fund
from research.long_signals import member_mask
from whale.data import BENCH

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
STEP = 21
HOLDS = (21, 63)
MIN_PRICE, MIN_DV = 5.0, 5e6


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    mem = pd.read_pickle(OUT / "membership.pkl")
    spans = {t: g for t, g in mem.groupby("ticker")}
    sp500 = {t: g for t, g in mem[mem["index"] == "sp500"].groupby("ticker")}
    spy = data[BENCH]
    cal = spy.index
    idx = np.arange(260, len(cal) - 1, STEP)
    dates = cal[idx]
    spy_o, spy_c = spy["Open"].to_numpy(), spy["Close"].to_numpy()

    def fwd(o, c, h):
        out = np.full(len(idx), np.nan)
        ok = idx + h < len(cal)
        out[ok] = c[idx[ok] + h] / o[idx[ok] + 1] - 1
        return out

    spy_f = {h: fwd(spy_o, spy_c, h) for h in HOLDS}
    spy_ret = pd.Series(spy_c, index=cal).pct_change()
    parts = []
    for n, (t, df) in enumerate(data.items(), 1):
        if t not in spans or len(df) < 300:
            continue
        r = df.reindex(cal)
        c, o, hi, v = r["Close"], r["Open"], r["High"], r["Volume"]
        ret = c.pct_change(fill_method=None)
        feats = pd.DataFrame({
            "price": c,
            "dv": (c * v).rolling(50, min_periods=40).mean(),
            "mom_12_1": c.shift(21) / c.shift(252) - 1,
            "mom_6_1": c.shift(21) / c.shift(126) - 1,
            "ret_1m": c / c.shift(21) - 1,
            "vol126": ret.rolling(126, min_periods=100).std() * np.sqrt(252),
            "hi52": c / hi.rolling(252, min_periods=200).max(),
            "trend200": c / c.rolling(200, min_periods=180).mean() - 1,
            "beta": ret.rolling(252, min_periods=200).cov(spy_ret) / spy_ret.rolling(252, min_periods=200).var(),
        }).iloc[idx]
        last = df.index[-1]
        c_exit = c.to_numpy().copy()
        if last < cal[-1] - pd.Timedelta(days=10):
            c_exit[cal > last] = df["Close"].iat[-1]
        keep = (feats["price"] >= MIN_PRICE) & (feats["dv"] >= MIN_DV) & feats["mom_6_1"].notna() \
            & member_mask(spans[t], dates)
        if not keep.any():
            continue
        feats["ticker"] = t
        feats["date"] = dates
        feats["in_sp500"] = member_mask(sp500[t], dates) if t in sp500 else False
        for h in HOLDS:
            feats[f"fwd{h}"] = fwd(o.to_numpy(), c_exit, h)
            feats[f"spy{h}"] = spy_f[h]
        parts.append(feats[keep.to_numpy()])
        if n % 400 == 0:
            print(f"  {n}/{len(data)}", flush=True)
    panel = pd.concat(parts, ignore_index=True)
    panel = attach_fund(panel, pd.read_pickle(OUT / "fundamentals.pkl"))
    sma = spy["Close"].rolling(200).mean()
    panel = panel.merge(pd.DataFrame({"date": dates, "spy_above_200": (spy["Close"] > sma).to_numpy()[idx]}), on="date")
    panel.to_pickle(OUT / "panel.pkl")
    per = panel.groupby("date").size()
    print(f"패널 {len(panel):,}행 · {panel.date.min():%Y-%m}~{panel.date.max():%Y-%m} · 날짜당 종목 수 "
          f"{per.min()}~{per.max()} (중앙 {int(per.median())}) · 재무 있음 {panel.roa.notna().mean():.0%}")


if __name__ == "__main__":
    main()

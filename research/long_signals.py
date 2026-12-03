"""장기(2005~) 신호 테이블 생성: 현재 점수 공식을 과거 전체에 그대로 적용한다.

현재 공식의 가중치·임계값은 2024-10~2026-09 자료로 정했으므로, 2024-10 이전 구간은 전부 표본 외(out-of-sample)다.

  * 신호일: SPY 거래일 10일 간격. 진입: 다음 거래일 시가. 종료: 20/60거래일 뒤 종가.
  * 보유 중 상장폐지·인수로 시세가 끊기면 마지막 종가로 청산한 것으로 본다 (delisted=True).
  * 과거 시점 지수 구성 여부(in_index)를 함께 기록한다.
  * 손절 규칙 검증용으로 trade_plan 의 손절·목표가를 일봉 경로에 적용한 수익률도 기록한다.

  python -m research.long_signals   # data/long/signals.pkl, universe.pkl
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from whale.config import StrategyConfig
from whale.data import BENCH
from whale.indicators import compute_features
from whale.strategy import MIN_BARS, score_at, trade_plan

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
HOLDS = (20, 60)
STEP = 10


def member_mask(spans: pd.DataFrame, dates: pd.DatetimeIndex) -> np.ndarray:
    m = np.zeros(len(dates), bool)
    for s, e in zip(spans["start"], spans["end"]):
        m |= (dates >= s) & (dates < e)
    return m


def path_exit(o, h, l, c, entry: float, stop: float, target: float | None) -> float:
    """진입 다음 날부터의 일봉(o,h,l,c)에 손절/목표가를 적용한 수익률. 같은 날 둘 다 닿으면 손절 우선(보수적)."""
    for k in range(len(c)):
        if not np.isfinite(c[k]):
            continue
        if o[k] <= stop:
            return o[k] / entry - 1          # 갭 하락: 시가에 손절
        if l[k] <= stop:
            return stop / entry - 1
        if target is not None and h[k] >= target:
            return max(o[k], target) / entry - 1
    last = c[np.isfinite(c)]
    return last[-1] / entry - 1 if len(last) else np.nan


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = StrategyConfig()
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    mem = pd.read_pickle(OUT / "membership.pkl")
    spans = {t: g for t, g in mem.groupby("ticker")}
    sp500_spans = {t: g for t, g in mem[mem["index"] == "sp500"].groupby("ticker")}

    spy = data[BENCH]
    cal = spy.index
    sig_idx = np.arange(MIN_BARS + 60, len(cal) - 1, STEP)
    sig_dates = cal[sig_idx]
    spy_o, spy_c = spy["Open"].to_numpy(), spy["Close"].to_numpy()

    def fwd(o: np.ndarray, c: np.ndarray, hold: int) -> np.ndarray:
        out = np.full(len(sig_idx), np.nan)
        ok = sig_idx + hold < len(cal)
        out[ok] = c[sig_idx[ok] + hold] / o[sig_idx[ok] + 1] - 1
        return out

    spy_fwd = {h: fwd(spy_o, spy_c, h) for h in HOLDS}
    uni = {k: {h: [np.zeros(len(sig_idx)), np.zeros(len(sig_idx))] for h in HOLDS} for k in ("all", "pit")}
    rows = []
    tickers = [t for t in data if t in spans]
    for n, t in enumerate(tickers, 1):
        df = data[t]
        if len(df) <= MIN_BARS + 60:
            continue
        if n % 200 == 0:
            print(f"  {n}/{len(tickers)} · 신호 {len(rows)}", flush=True)
        f = compute_features(df, cfg.spike_mult, spy["Close"])
        last_day = df.index[-1]
        ended = last_day < cal[-1] - pd.Timedelta(days=10)       # 시세가 끊긴 종목 (상폐·인수)
        r = df.reindex(cal)
        o, h, l, c = (r[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
        c_exit = c.copy()
        if ended:                                                 # 끊긴 뒤에는 마지막 종가로 청산
            after = cal > last_day
            c_exit[after] = df["Close"].iat[-1]
        pos = f.index.get_indexer(sig_dates)                      # 종목 자체 인덱스에서의 위치
        close = np.where(pos >= 0, f["close"].to_numpy()[pos], np.nan)
        dv = np.where(pos >= 0, f["dollar_vol50"].to_numpy()[pos], np.nan)
        liquid = (pos >= MIN_BARS) & (close >= cfg.min_price) & (close <= cfg.max_price) & (dv >= cfg.min_dollar_volume)
        if not liquid.any():
            continue
        in_idx = member_mask(spans[t], sig_dates)
        in_500 = member_mask(sp500_spans[t], sig_dates) if t in sp500_spans else np.zeros(len(sig_dates), bool)
        fw = {hd: fwd(o, c_exit, hd) for hd in HOLDS}
        for hd in HOLDS:
            for key, mask in (("all", liquid), ("pit", liquid & in_idx)):
                ok = mask & np.isfinite(fw[hd])
                uni[key][hd][0][ok] += fw[hd][ok]
                uni[key][hd][1][ok] += 1

        h52, l52 = f["h52"].to_numpy(), f["l52"].to_numpy()
        cl = f["close"].to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            hh, ll = np.where(pos >= 0, h52[pos], np.nan), np.where(pos >= 0, l52[pos], np.nan)
            cand = liquid & ((close - ll) / (hh - ll) <= cfg.max_range_position) & (1 - close / hh >= cfg.min_drawdown)
        for j in np.flatnonzero(cand):
            ps = score_at(f, int(pos[j]), cfg)
            if not ps.passed:
                continue
            gi = sig_idx[j]
            entry = o[gi + 1] if gi + 1 < len(cal) else np.nan
            if not np.isfinite(entry) or entry <= 0:
                continue
            m = ps.metrics
            pi = int(pos[j])
            plan = trade_plan(m)
            risk = plan["risk_pct"]
            end = min(gi + 60, len(cal) - 1)
            seg = slice(gi + 1, end + 1)
            # 진입일 당일은 시가 진입 후의 저가·고가부터 본다
            stop_only = path_exit(np.r_[entry, o[gi + 2:end + 1]], h[seg], l[seg], c_exit[seg],
                                  entry, entry * (1 - risk), None)
            stop_tgt = path_exit(np.r_[entry, o[gi + 2:end + 1]], h[seg], l[seg], c_exit[seg],
                                 entry, entry * (1 - risk), entry * (1 + 2 * risk))
            p = m["parts"]
            rows.append(dict(
                date=sig_dates[j], ticker=t, total=ps.total, whale=ps.whale, bottom=ps.bottom, vcp=ps.chart,
                **{f"s_{k}": v for k, v in p.items()}, setup=m["setup"], drawdown=m["drawdown"],
                days_since_low=m["days_since_low"], dollar_vol=m["dollar_vol50"], risk=risk,
                ret20=cl[pi] / cl[pi - 20] - 1, ret60=m["ret60"],
                mom_12_1=cl[pi - 21] / cl[pi - 252] - 1 if pi >= 252 else np.nan,
                vol=m["atr14"] / m["price"], rsi=m["rsi"], above_low=m["above_low"],
                above_ema20=bool(m["above_ema20"]), rs60=m["ret60"] - (spy_c[gi] / spy_c[gi - 60] - 1),
                fwd20=fw[20][j], fwd60=fw[60][j], spy20=spy_fwd[20][j], spy60=spy_fwd[60][j],
                stop60=stop_only if gi + 60 < len(cal) else np.nan,
                stoptgt60=stop_tgt if gi + 60 < len(cal) else np.nan,
                delisted=bool(ended and cal[min(gi + 60, len(cal) - 1)] > last_day),
                in_index=bool(in_idx[j]), in_sp500=bool(in_500[j]),
            ))

    sig = pd.DataFrame(rows)
    sig.to_pickle(OUT / "signals.pkl")
    with np.errstate(invalid="ignore"):
        u = pd.DataFrame({"date": sig_dates, **{f"spy{h}": spy_fwd[h] for h in HOLDS},
                          **{f"{k}{h}": uni[k][h][0] / uni[k][h][1] for k in uni for h in HOLDS},
                          **{f"n_{k}": uni[k][60][1] for k in uni}})
    sma200 = spy["Close"].rolling(200).mean()
    u["spy_above_200"] = (spy["Close"] > sma200).to_numpy()[sig_idx]
    u["spy_dd"] = (1 - spy["Close"] / spy["Close"].rolling(252, min_periods=100).max()).to_numpy()[sig_idx]
    u.to_pickle(OUT / "universe.pkl")
    print(f"신호 {len(sig):,}건 · {sig.date.min():%Y-%m} ~ {sig.date.max():%Y-%m} · 종목 {sig.ticker.nunique()}")


if __name__ == "__main__":
    main()

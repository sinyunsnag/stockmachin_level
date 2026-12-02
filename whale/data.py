"""yfinance 일봉 다운로드 + 당일 캐시."""
from __future__ import annotations

import hashlib
import pickle
from datetime import date
from pathlib import Path

import pandas as pd
import yfinance as yf

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
BENCH = "SPY"


def _split(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    if not isinstance(raw.columns, pd.MultiIndex):
        raw = pd.concat({tickers[0]: raw}, axis=1)
    level0 = set(raw.columns.get_level_values(0))
    for t in tickers:
        if t not in level0:
            continue
        df = raw[t].dropna(subset=["Close"])
        # 거래 없는 날 제거. 단 VIX·금리 같은 지수는 거래량이 항상 0이므로 제외하지 않는다
        if "Volume" in df and (df["Volume"] > 0).any():
            df = df[df["Volume"] > 0]
        if len(df) > 0:
            df.index = pd.to_datetime(df.index).tz_localize(None)
            out[t] = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    return out


def download(tickers: list[str], period: str = "2y", use_cache: bool = True,
             chunk: int = 150, verbose: bool = True, *,
             price_only: bool = False) -> dict[str, pd.DataFrame]:
    """{ticker: OHLCV DataFrame}. 벤치마크(SPY)는 항상 포함된다."""
    tickers = sorted(set(tickers) | {BENCH})
    key = hashlib.md5(",".join(tickers).encode()).hexdigest()[:10]
    cutoff = None
    suffix = ""
    if price_only:
        now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
        cutoff = now.normalize() - pd.Timedelta(days=int(now.hour < 16))
        suffix = f"_price_{cutoff:%Y%m%d}"
    cache = CACHE_DIR / f"{date.today():%Y%m%d}_{period}_{key}{suffix}.pkl"
    if use_cache and cache.exists():
        with cache.open("rb") as fh:
            return pickle.load(fh)

    data: dict[str, pd.DataFrame] = {}
    for n in range(0, len(tickers), chunk):
        part = tickers[n: n + chunk]
        if verbose:
            print(f"  시세 다운로드 {n + len(part)}/{len(tickers)}", flush=True)
        raw = yf.download(part, period=period, auto_adjust=not price_only, group_by="ticker",
                          threads=True, progress=False)
        data.update(_split(raw, part))

    if cutoff is not None:
        data = {ticker: frame.loc[:cutoff] for ticker, frame in data.items() if frame.index[0] <= cutoff}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with cache.open("wb") as fh:
        pickle.dump(data, fh)
    return data

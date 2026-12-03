"""Yahoo 실적 발표 이력(발표 시각, EPS 예상·실제, 서프라이즈 %)을 종목별로 받아 저장한다 (2002년경부터).

  python -m research.earnings        # data/long/earn/<티커>.pkl → data/long/earnings.pkl
중간에 끊겨도 받은 종목은 건너뛴다.
"""
from __future__ import annotations

import pickle
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import yfinance as yf

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
DIR = OUT / "earn"


def one(t: str) -> int:
    path = DIR / f"{t}.pkl"
    if path.exists():
        return 0
    for attempt in range(3):
        try:
            e = yf.Ticker(t).get_earnings_dates(limit=100)
            e = pd.DataFrame() if e is None else e
            e.to_pickle(path)
            return len(e)
        except Exception as ex:  # noqa: BLE001
            if "No earnings dates" in str(ex) or "delisted" in str(ex):
                pd.DataFrame().to_pickle(path)
                return 0
            time.sleep(5 * (attempt + 1))
    return -1


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    warnings.filterwarnings("ignore")
    DIR.mkdir(parents=True, exist_ok=True)
    with (OUT / "prices.pkl").open("rb") as fh:
        tickers = sorted(pickle.load(fh))
    done = fail = 0
    with ThreadPoolExecutor(3) as ex:
        for n, res in enumerate(ex.map(one, tickers), 1):
            fail += res < 0
            done += res > 0
            if n % 100 == 0:
                print(f"  {n}/{len(tickers)} · 새로 받음 {done} · 실패 {fail}", flush=True)
    rows = []
    for p in DIR.glob("*.pkl"):
        e = pd.read_pickle(p)
        if len(e):
            e = e.reset_index().rename(columns={e.index.name or "index": "when", "EPS Estimate": "est",
                                                "Reported EPS": "actual", "Surprise(%)": "surprise"})
            e["ticker"] = p.stem
            rows.append(e[["ticker", "when", "est", "actual", "surprise"]])
    allr = pd.concat(rows, ignore_index=True).dropna(subset=["actual"])
    allr.to_pickle(OUT / "earnings.pkl")
    print(f"실적 발표 {len(allr):,}건 · 종목 {allr.ticker.nunique():,} · {allr.when.min():%Y-%m} ~ {allr.when.max():%Y-%m} · 실패 {fail}")


if __name__ == "__main__":
    main()

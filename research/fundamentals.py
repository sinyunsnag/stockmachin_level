"""SEC XBRL 'frames' API 로 연간 재무 데이터를 받아 시점 기준(point-in-time) 재무 건전성 지표를 만든다.

미래 정보 누수를 막기 위해 회계연도 종료일 + 90일 이후에만 그 값을 쓸 수 있다고 본다 (10-K 제출 기한).

지표 (모두 학계에서 오래 검증된 것)
  accruals   (순이익 - 영업현금흐름) / 총자산   낮을수록 이익의 질이 좋음 (Sloan 1996)
  cfo_a      영업현금흐름 / 총자산              높을수록 좋음
  roa        순이익 / 총자산
  leverage   총부채 / 총자산                     낮을수록 안전
  d_roa      ROA 전년 대비 변화
  f_score    위 항목으로 만든 0~5점 건전성 점수 (Piotroski F-score 의 축약판)

  python -m research.fundamentals     # data/long/fundamentals.pkl
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from whale.early import BOT_UA, _cik_to_ticker

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
CONCEPTS = {
    "assets": ("Assets", True),
    "liabilities": ("Liabilities", True),
    "equity": ("StockholdersEquity", True),
    "net_income": ("NetIncomeLoss", False),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities", False),
    "cfo2": ("NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", False),
}
LAG_DAYS = 90


def frame(tag: str, year: int, instant: bool) -> pd.DataFrame:
    period = f"CY{year}Q4I" if instant else f"CY{year}"
    url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json"
    for attempt in range(4):
        r = requests.get(url, headers=BOT_UA, timeout=60)
        if r.status_code == 404:
            return pd.DataFrame(columns=["cik", "end", "val"])
        if r.ok:
            return pd.DataFrame(r.json()["data"])[["cik", "end", "val"]]
        time.sleep(2 * (attempt + 1))
    r.raise_for_status()


def build(first: int = 2008, last: int | None = None) -> pd.DataFrame:
    last = last or pd.Timestamp.today().year - 1
    cik2t = _cik_to_ticker()
    parts = []
    for year in range(first, last + 1):
        cols = {}
        for name, (tag, instant) in CONCEPTS.items():
            f = frame(tag, year, instant)
            time.sleep(0.15)                       # SEC 요청 한도(초당 10회) 준수
            if not f.empty:
                cols[name] = f.drop_duplicates("cik").set_index("cik")
        if "assets" not in cols:
            continue
        d = pd.DataFrame({k: v["val"] for k, v in cols.items()})
        d["end"] = pd.to_datetime(cols["assets"]["end"])
        d["year"] = year
        parts.append(d.reset_index())
        print(f"  {year}: {len(d):,}개사", flush=True)
    f = pd.concat(parts, ignore_index=True)
    f["cfo"] = f["cfo"].fillna(f.get("cfo2"))
    f["ticker"] = f["cik"].map(cik2t)
    f = f.dropna(subset=["ticker", "assets"]).query("assets > 0").sort_values(["ticker", "year"])
    f["liabilities"] = f["liabilities"].fillna(f["assets"] - f["equity"])
    f["roa"] = f["net_income"] / f["assets"]
    f["cfo_a"] = f["cfo"] / f["assets"]
    f["accruals"] = (f["net_income"] - f["cfo"]) / f["assets"]
    f["leverage"] = f["liabilities"] / f["assets"]
    g = f.groupby("ticker")
    consecutive = g["year"].diff() == 1
    f["d_roa"] = g["roa"].diff().where(consecutive)
    f["d_lev"] = g["leverage"].diff().where(consecutive)
    f["f_score"] = ((f.roa > 0).astype(float) + (f.cfo_a > 0) + (f.accruals < 0) + (f.d_roa > 0) + (f.d_lev < 0))
    f.loc[f[["roa", "cfo_a"]].isna().any(axis=1), "f_score"] = np.nan
    f["available"] = f["end"] + pd.Timedelta(days=LAG_DAYS)
    return f[["ticker", "year", "end", "available", "roa", "cfo_a", "accruals", "leverage", "d_roa", "d_lev", "f_score"]]


def attach(sig: pd.DataFrame, fund: pd.DataFrame) -> pd.DataFrame:
    """신호(date, ticker)에 그 시점에 알 수 있었던 최신 연간 재무 지표를 붙인다 (최대 18개월 전 것까지)."""
    s = sig.assign(date=sig["date"].astype("datetime64[ns]")).sort_values("date")
    f = fund.assign(available=fund["available"].astype("datetime64[ns]")).sort_values("available")
    out = pd.merge_asof(s, f.drop(columns=["year", "end"]), left_on="date", right_on="available", by="ticker",
                        tolerance=pd.Timedelta(days=550))
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    fund = build()
    fund.to_pickle(OUT / "fundamentals.pkl")
    print(f"재무 데이터 {len(fund):,}행 · 종목 {fund.ticker.nunique():,} · {fund.year.min()}~{fund.year.max()}")

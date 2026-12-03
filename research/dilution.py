"""유상증자·희석 공시 검증.

SEC 분기별 공시 목록(form.idx, 2004~)에서 증권 발행 관련 공시를 모은다.
  offering : 424B1 / 424B4 / 424B5  — 실제 주식·채권 발행 확정 설명서 (증자 실행)
  shelf    : S-3 / S-3ASR / S-1      — 발행 등록 (앞으로 찍을 준비)
  (424B2 는 은행 구조화 채권이 대부분이라 제외)
신호일까지 최근 90일 / 180일 안에 해당 공시가 있었는지로 바닥권 종목의 이후 성과를 비교한다.

  python -m research.dilution          # 공시 목록 수집 → data/long/offerings.pkl, 검증 결과 출력
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from whale.early import BOT_UA, _cik_to_ticker

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
FORMS = {"424B1": "offering", "424B4": "offering", "424B5": "offering",
         "S-3": "shelf", "S-3ASR": "shelf", "S-1": "shelf"}
PERIODS = [("05-09", "2005", "2009"), ("10-14", "2010", "2014"), ("15-19", "2015", "2019"), ("20-25", "2020", "2025")]


def quarter(y: int, q: int) -> pd.DataFrame:
    path = OUT / "formidx" / f"{y}Q{q}.pkl"
    if path.exists():
        return pd.read_pickle(path)
    url = f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx"
    rows = []
    for attempt in range(4):
        try:
            with requests.get(url, headers=BOT_UA, timeout=600, stream=True) as r:
                if r.status_code == 404:
                    return pd.DataFrame(columns=["form", "cik", "date"])
                r.raise_for_status()
                for raw in r.iter_lines():
                    line = raw.decode("latin1")
                    form = line[:12].strip()
                    if form not in FORMS:
                        continue
                    m = re.match(r"^(.*?)\s{2,}(.*?)\s{2,}(\d+)\s+(\d{4}-\d{2}-\d{2})", line)
                    if m:
                        rows.append((m.group(1).strip(), int(m.group(3)), m.group(4)))
            break
        except requests.RequestException:
            time.sleep(10 * (attempt + 1))
    df = pd.DataFrame(rows, columns=["form", "cik", "date"])
    df["date"] = pd.to_datetime(df["date"])
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(path)
    return df


def collect() -> pd.DataFrame:
    today = pd.Timestamp.today()
    parts = []
    for y in range(2004, today.year + 1):
        for q in range(1, 5):
            if pd.Timestamp(year=y, month=3 * q - 2, day=1) > today:
                break
            d = quarter(y, q)
            parts.append(d)
            print(f"  {y}Q{q}: {len(d):,}건", flush=True)
            time.sleep(0.2)
    df = pd.concat(parts, ignore_index=True)
    df["kind"] = df["form"].map(FORMS)
    df["ticker"] = df["cik"].map(_cik_to_ticker())
    return df.dropna(subset=["ticker"])


def attach(sig: pd.DataFrame, filings: pd.DataFrame) -> pd.DataFrame:
    by = {(t, k): np.sort(g["date"].to_numpy()) for (t, k), g in filings.groupby(["ticker", "kind"])}
    out = {}
    for k in ("offering", "shelf"):
        for days in (90, 180):
            col = np.zeros(len(sig), bool)
            for n, (t, d) in enumerate(zip(sig["ticker"], sig["date"].to_numpy())):
                arr = by.get((t, k))
                if arr is None:
                    continue
                lo = np.searchsorted(arr, d - np.timedelta64(days, "D"), side="right")
                hi = np.searchsorted(arr, d, side="right")
                col[n] = hi > lo
            out[f"{k}{days}"] = col
    return sig.assign(**out)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cache = OUT / "offerings.pkl"
    if cache.exists():
        filings = pd.read_pickle(cache)
    else:
        filings = collect()
        filings.to_pickle(cache)
    print(f"발행 공시 {len(filings):,}건 · 종목 {filings.ticker.nunique():,} · "
          + ", ".join(f"{k} {v:,}" for k, v in filings.kind.value_counts().items()))

    df = pd.read_pickle(OUT / "reversal.pkl")
    df = df[df.date <= "2025-11-30"].copy()
    covered = df.ticker.isin(set(filings.ticker))
    print(f"바닥권 신호 {len(df):,}건 중 SEC 티커 매핑 가능 {covered.mean():.0%} (상장폐지 종목은 현재 티커 목록에 없어 일부 누락)")
    df = attach(df, filings)
    df["crash"] = df.min_dn <= -0.5
    df["rule"] = df["x:+50% 목표 · 최대 1년"] - 0.003

    print(f"\n{'그룹':<26}{'건수':>7}{'반토막':>8}{'+50%도달':>9}{'1년 중앙':>9}{'1년 평균':>9}{'+50%규칙':>9}   구간별 1년 평균(날짜별) 차이: 있음 − 없음")
    for col, label in [("offering90", "최근 90일 증자 실행"), ("offering180", "최근 180일 증자 실행"),
                       ("shelf90", "최근 90일 발행 등록"), ("shelf180", "최근 180일 발행 등록")]:
        for flag, lab in ((True, "있음"), (False, "없음")):
            x = df[df[col] == flag]
            per = []
            if flag:
                for _, a, b in PERIODS:
                    p = df[(df.date >= a) & (df.date <= f"{b}-12-31")]
                    yes, no = p[p[col]], p[~p[col]]
                    per.append(yes.groupby("date").r252.mean().mean() - no.groupby("date").r252.mean().mean()
                               if len(yes) >= 30 else np.nan)
            print(f"{label + ' ' + lab:<26}{len(x):>7}{x.crash.mean():>8.0%}{(x.max_up >= .5).mean():>9.0%}"
                  f"{x.r252.median():>+9.1%}{x.r252.mean():>+9.1%}{x.rule.mean():>+9.1%}"
                  + ("   " + " ".join(f"{v:+.1%}" for v in per) if per else ""))
    df.to_pickle(OUT / "dilution_sig.pkl")


if __name__ == "__main__":
    main()

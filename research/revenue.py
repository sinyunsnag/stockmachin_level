"""분기 매출 추세: '사업은 멀쩡한데 주가만 빠진 종목'이 더 잘 회복하는가.

SEC XBRL frames API (분기, 2009~)에서 매출을 받아 전년 같은 분기 대비 증가율(YoY)을 만든다.
미래 정보 누수 방지: 분기 종료 + 60일 뒤부터만 그 매출을 알 수 있었다고 본다 (10-Q 제출 기한 40~45일).
매출 태그는 회사·연도마다 달라서 세 가지를 순서대로 쓴다.

  python -m research.revenue fetch     # data/long/revenue.pkl
  python -m research.revenue           # 검증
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
TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax"]
LAG_DAYS = 60
TRAIN_HALVES = [("2009-01-01", "2012-12-31"), ("2013-01-01", "2016-12-31")]
TEST = ("2017-01-01", "2025-11-30")


def frame(tag: str, y: int, q: int) -> pd.DataFrame:
    url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{y}Q{q}.json"
    for attempt in range(4):
        r = requests.get(url, headers=BOT_UA, timeout=60)
        if r.status_code == 404:
            return pd.DataFrame(columns=["cik", "end", "val"])
        if r.ok:
            return pd.DataFrame(r.json()["data"])[["cik", "end", "val"]]
        time.sleep(2 * (attempt + 1))
    r.raise_for_status()


def fetch() -> pd.DataFrame:
    today = pd.Timestamp.today()
    rows = []
    for y in range(2008, today.year + 1):
        for q in range(1, 5):
            if pd.Timestamp(year=y, month=3 * q, day=1) + pd.offsets.MonthEnd(0) > today:
                break
            got = None
            for tag in TAGS:                      # 앞 태그에 없는 회사만 다음 태그로 채운다
                f = frame(tag, y, q)
                time.sleep(0.12)
                if f.empty:
                    continue
                f = f.drop_duplicates("cik").set_index("cik")
                got = f if got is None else pd.concat([got, f[~f.index.isin(got.index)]])
            if got is not None:
                got = got.reset_index().assign(y=y, q=q)
                rows.append(got)
                print(f"  {y}Q{q}: {len(got):,}개사", flush=True)
    df = pd.concat(rows, ignore_index=True)
    df["ticker"] = df["cik"].map(_cik_to_ticker())
    df = df.dropna(subset=["ticker"]).query("val > 0")
    df["end"] = pd.to_datetime(df["end"])
    df = df.sort_values(["ticker", "y", "q"])
    prev = df.set_index(["ticker", "y", "q"])["val"]
    key = list(zip(df.ticker, df.y - 1, df.q))
    df["rev_yoy"] = df["val"].to_numpy() / prev.reindex(key).to_numpy() - 1
    # 2분기 연속 추세: 직전 분기의 YoY 도 붙인다
    df["rev_yoy_prev"] = df.groupby("ticker")["rev_yoy"].shift(1)
    df["available"] = df["end"] + pd.Timedelta(days=LAG_DAYS)
    return df[["ticker", "y", "q", "end", "available", "val", "rev_yoy", "rev_yoy_prev"]]


def attach(sig: pd.DataFrame, rev: pd.DataFrame) -> pd.DataFrame:
    s = sig.assign(date=sig["date"].astype("datetime64[ns]")).sort_values("date")
    r = rev.assign(available=rev["available"].astype("datetime64[ns]")).sort_values("available")
    return pd.merge_asof(s, r[["ticker", "available", "rev_yoy", "rev_yoy_prev"]], left_on="date",
                         right_on="available", by="ticker", tolerance=pd.Timedelta(days=200))


def bucket(x: pd.Series, prev: pd.Series) -> pd.Series:
    out = pd.Series("매출 정보 없음", index=x.index)
    out[x < -0.05] = "매출 감소 (-5% 이하)"
    out[(x >= -0.05) & (x < 0.05)] = "매출 정체 (±5%)"
    out[x >= 0.05] = "매출 증가 (+5% 이상)"
    out[(x >= 0.10) & (prev >= 0.10)] = "매출 2분기 연속 +10% 이상"
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        df = fetch()
        df.to_pickle(OUT / "revenue.pkl")
        print(f"분기 매출 {len(df):,}행 · 종목 {df.ticker.nunique():,} · YoY 있음 {df.rev_yoy.notna().mean():.0%}")
        return
    rev = pd.read_pickle(OUT / "revenue.pkl")
    df = pd.read_pickle(OUT / "reversal.pkl")
    df = attach(df[(df.date >= "2009-07-01") & (df.date <= "2025-11-30")], rev)
    df["grp"] = bucket(df.rev_yoy, df.rev_yoy_prev)
    df["crash"] = df.min_dn <= -0.5
    df["rule"] = df["x:+50% 목표 · 최대 1년"] - 0.003
    print(f"바닥권 신호 {len(df):,}건 (2009.7~2025.11) · 매출 정보 붙음 {df.rev_yoy.notna().mean():.0%}")
    order = ["매출 감소 (-5% 이하)", "매출 정체 (±5%)", "매출 증가 (+5% 이상)", "매출 2분기 연속 +10% 이상", "매출 정보 없음"]

    def table(x: pd.DataFrame, title: str) -> None:
        print(f"\n[{title}]")
        print(f"{'그룹':<24}{'건수':>7}{'반토막':>8}{'+50%도달':>9}{'1년 중앙':>9}{'SPY 중앙':>9}{'+50%규칙':>9}")
        for g in order:
            y = x[x.grp == g]
            if len(y) < 50:
                continue
            print(f"{g:<24}{len(y):>7}{y.crash.mean():>8.0%}{(y.max_up >= .5).mean():>9.0%}{y.r252.median():>+9.1%}"
                  f"{y.spy252.median():>+9.1%}{y.rule.mean():>+9.1%}")

    for (a, b), lab in zip(TRAIN_HALVES + [TEST], ["학습 전반 2009.7~2012", "학습 후반 2013~2016", "검증 2017~2025 (처음 보는 기간)"]):
        table(df[(df.date >= a) & (df.date <= b)], lab)
    t = df[(df.date >= TEST[0]) & (df.date <= TEST[1])]
    for lab, m in [("검증 · S&P500 대형주", t.in_sp500), ("검증 · 중소형주", ~t.in_sp500)]:
        table(t[m], lab)
    for st in ["하락 추세", "상승 전환 직후", "상승 지속"]:
        table(t[t.state == st], f"검증 · 시장 {st}")
    # 날짜별로 같은 날 비교 (시기 효과 제거): 매출 증가 − 매출 감소
    d = t[t.grp.isin(order[:4])]
    per = d.groupby(["date", d.grp.str.startswith("매출 감소")]).r252.mean().unstack()
    if per.shape[1] == 2:
        diff = (per[False] - per[True]).dropna()
        print(f"\n같은 날 비교 (검증 구간): 매출이 줄지 않은 종목 − 매출 감소 종목, 1년 수익 평균 차이 {diff.mean():+.1%} "
              f"· 앞선 날 비율 {(diff > 0).mean():.0%} ({len(diff)}일)")
        print("  연도별: " + " ".join(f"{y}:{v:+.0%}" for y, v in diff.groupby(diff.index.year).mean().items()))


if __name__ == "__main__":
    main()

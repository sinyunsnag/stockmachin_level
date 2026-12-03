"""증권사 의견 변화(등급 상향·하향, 목표가 상향·하향)가 바닥권 종목의 반등을 예측하는가.

Yahoo 등급 변경 이력(2012~): 날짜, 증권사, 이전·새 등급, 목표가. 신호일 '이전'에 발표된 것만 쓴다.
  up90 / down90       : 최근 90일 등급 상향 / 하향 건수
  pt_up90 / pt_down90 : 최근 90일 목표가 상향 / 하향 건수
  학습 2012~2017, 검증 2018~2025.

  python -m research.analyst fetch    # data/long/analyst/<티커>.pkl → data/long/analyst.pkl
  python -m research.analyst
"""
from __future__ import annotations

import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
DIR = OUT / "analyst"
TRAIN = ("2012-06-01", "2017-12-31")
TEST = ("2018-01-01", "2025-11-30")


def one(t: str) -> int:
    path = DIR / f"{t}.pkl"
    if path.exists():
        return 0
    for attempt in range(3):
        try:
            u = yf.Ticker(t).upgrades_downgrades
            u = pd.DataFrame() if u is None else u
            u.to_pickle(path)
            return len(u)
        except Exception:  # noqa: BLE001
            time.sleep(5 * (attempt + 1))
    return -1


def fetch() -> None:
    warnings.filterwarnings("ignore")
    DIR.mkdir(parents=True, exist_ok=True)
    tickers = sorted(pd.read_pickle(OUT / "signals.pkl").ticker.unique())
    fail = 0
    with ThreadPoolExecutor(3) as ex:
        for n, r in enumerate(ex.map(one, tickers), 1):
            fail += r < 0
            if n % 200 == 0:
                print(f"  {n}/{len(tickers)} · 실패 {fail}", flush=True)
    rows = []
    for p in DIR.glob("*.pkl"):
        u = pd.read_pickle(p)
        if len(u):
            u = u.reset_index()
            u["ticker"] = p.stem
            rows.append(u)
    a = pd.concat(rows, ignore_index=True)
    a["GradeDate"] = pd.to_datetime(a["GradeDate"]).dt.tz_localize(None)
    a.to_pickle(OUT / "analyst.pkl")
    print(f"의견 변경 {len(a):,}건 · 종목 {a.ticker.nunique():,} · {a.GradeDate.min():%Y-%m} ~ {a.GradeDate.max():%Y-%m} · 실패 {fail}")


def attach(sig: pd.DataFrame, a: pd.DataFrame, days: int = 90) -> pd.DataFrame:
    a = a.copy()
    a["up"] = a.Action.eq("up")
    a["down"] = a.Action.eq("down")
    a["pt_up"] = a.priceTargetAction.eq("Raises")
    a["pt_down"] = a.priceTargetAction.eq("Lowers")
    cols = {k: np.zeros(len(sig)) for k in ("up90", "down90", "pt_up90", "pt_down90", "n90")}
    by = {t: g.sort_values("GradeDate") for t, g in a.groupby("ticker")}
    for i, (t, d) in enumerate(zip(sig.ticker, sig.date)):
        g = by.get(t)
        if g is None:
            continue
        gd = g.GradeDate.to_numpy()
        lo = np.searchsorted(gd, np.datetime64(d - pd.Timedelta(days=days)), side="right")
        hi = np.searchsorted(gd, np.datetime64(d), side="left")          # 신호일 당일 발표분은 제외
        w = g.iloc[lo:hi]
        if len(w):
            cols["up90"][i], cols["down90"][i] = w.up.sum(), w.down.sum()
            cols["pt_up90"][i], cols["pt_down90"][i] = w.pt_up.sum(), w.pt_down.sum()
            cols["n90"][i] = len(w)
    return sig.assign(**cols, covered=sig.ticker.isin(by.keys()))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        fetch()
        return
    df = pd.read_pickle(OUT / "reversal.pkl")
    df = df[(df.date >= TRAIN[0]) & (df.date <= TEST[1])].copy()
    df = attach(df, pd.read_pickle(OUT / "analyst.pkl"))
    df["crash"] = df.min_dn <= -0.5
    df["rule"] = df["x:+50% 목표 · 최대 1년"] - 0.003
    print(f"바닥권 신호 {len(df):,}건 (2012.6~2025.11) · 이력 있는 종목 {df.covered.mean():.0%} · "
          f"최근 90일 의견 변경 있음 {(df.n90 > 0).mean():.0%}")
    groups = {
        "등급 상향 > 하향": df.up90 > df.down90, "등급 하향 > 상향": df.down90 > df.up90,
        "등급 변경 없음·동수": df.up90 == df.down90,
        "목표가 상향 > 하향": df.pt_up90 > df.pt_down90, "목표가 하향 > 상향": df.pt_down90 > df.pt_up90,
        "의견 변경 0건 (관심 없음)": df.n90 == 0,
    }
    for lab, (a, b) in [("학습 2012.6~2017", TRAIN), ("검증 2018~2025 (처음 보는 기간)", TEST)]:
        x = df[(df.date >= a) & (df.date <= b)]
        print(f"\n[{lab}] {len(x):,}건")
        print(f"{'그룹':<24}{'건수':>7}{'반토막':>8}{'+50%도달':>9}{'1년 중앙':>9}{'SPY 중앙':>9}{'+50%규칙':>9}")
        for g, m in groups.items():
            y = x[m.loc[x.index]]
            if len(y) < 50:
                continue
            print(f"{g:<24}{len(y):>7}{y.crash.mean():>8.0%}{(y.max_up >= .5).mean():>9.0%}{y.r252.median():>+9.1%}"
                  f"{y.spy252.median():>+9.1%}{y.rule.mean():>+9.1%}")
    t = df[(df.date >= TEST[0]) & (df.date <= TEST[1])]
    for name, m in [("등급 상향 > 하향", t.up90 > t.down90), ("목표가 상향 > 하향", t.pt_up90 > t.pt_down90)]:
        per = t.groupby(["date", m]).r252.mean().unstack()
        if per.shape[1] == 2:
            diff = (per[True] - per[False]).dropna()
            print(f"\n같은 날 비교 (검증): {name} − 나머지, 1년 수익 평균 차이 {diff.mean():+.1%} · 앞선 날 비율 "
                  f"{(diff > 0).mean():.0%} ({len(diff)}일) · 연도별 "
                  + " ".join(f"{y}:{v:+.0%}" for y, v in diff.groupby(diff.index.year).mean().items()))
    for st in ["하락 추세", "상승 전환 직후", "상승 지속"]:
        x = t[t.state == st]
        up, rest = x[x.pt_up90 > x.pt_down90], x[~(x.pt_up90 > x.pt_down90)]
        print(f"  검증 · 시장 {st}: 목표가 상향 우세 1년 중앙 {up.r252.median():+.1%} ({len(up)}) vs 나머지 {rest.r252.median():+.1%} ({len(rest)})")


if __name__ == "__main__":
    main()

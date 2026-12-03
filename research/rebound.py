"""반등하는 바닥권 종목의 특징.

  깔끔한 반등(clean) = 1년 안에 진입가 대비 -30% 아래로 한 번도 안 빠지고, 1년 뒤 +20% 이상
  계속 하락(fall)    = 1년 안에 -50% 이하를 경험
  새 요인: 업종(동일가중 섹터 ETF) 의 52주 고점 대비 하락폭, 종목 하락폭 − 업종 하락폭(혼자 빠진 정도)
  방법: 학습(2005~2015) 전·후반 모두에서 '좋은 쪽 20%' 의 깔끔한 반등 비율이 +3%p 이상 높은 요인만 채택,
        검증(2016~2025) 에서 처음 평가.

  python -m research.rebound
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research.losers import load as load_candidates
from whale.sector import SECTOR_ETF
from whale.universe import load_meta

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
TRAIN_HALVES = [("2005-01-01", "2010-06-30"), ("2010-07-01", "2015-12-31")]
TEST = ("2016-01-01", "2025-11-30")
CANDIDATES = {
    "sector_dd": "업종 하락폭", "lone": "혼자 빠진 정도", "sector_ret60": "업종 60일 수익",
    "leverage": "부채비율", "cfo_a": "영업현금흐름/자산", "roa": "ROA", "accruals": "발생액", "f_score": "재무 건전성",
    "d_roa": "ROA 변화", "ins_cluster": "내부자 매수 인원", "sue": "최근 실적 서프라이즈", "ear": "실적 발표일 반응",
    "ret20": "최근 20일 수익", "ret60": "최근 60일 수익", "mom_12_1": "12-1개월 모멘텀", "vol": "변동성",
    "drawdown": "고점 대비 하락폭", "above_low": "저점 대비 반등폭", "dollar_vol": "거래대금",
    "days_since_low": "신저가 이후 경과일", "whale": "고래 매집", "rsi": "RSI",
}


def add_sector(df: pd.DataFrame) -> pd.DataFrame:
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    meta = load_meta()
    sec = df["ticker"].map(meta["sector"]) if "sector" in meta else pd.Series(np.nan, index=df.index)
    etf = sec.map(SECTOR_ETF)
    dd, r60 = np.full(len(df), np.nan), np.full(len(df), np.nan)
    for e in etf.dropna().unique():
        if e not in data:
            continue
        c = data[e]["Close"]
        hi = c.rolling(252, min_periods=150).max()
        m = (etf == e).to_numpy()
        dates = df.loc[m, "date"]
        dd[m] = (1 - c / hi).reindex(dates, method="ffill").to_numpy()
        r60[m] = (c / c.shift(60) - 1).reindex(dates, method="ffill").to_numpy()
    return df.assign(sector=sec, sector_dd=dd, sector_ret60=r60, lone=df["drawdown"] - dd)


def good20(x: pd.DataFrame, col: str, sign: int) -> pd.Series:
    r = x.groupby("date")[col].rank(pct=True)
    return (r > 0.8) if sign > 0 else (r <= 0.2)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    df = add_sector(load_candidates())
    df["clean"] = ((df.min_dn > -0.3) & (df.r252 >= 0.2)).astype(float)
    df["fall"] = (df.min_dn <= -0.5).astype(float)
    print(f"후보군(움직임 상위 30%) {len(df):,}건 · 깔끔한 반등 {df.clean.mean():.0%} · 계속 하락 {df.fall.mean():.0%} · "
          f"업종 정보 있음 {df.sector_dd.notna().mean():.0%}")

    tr = df[df.date <= TRAIN_HALVES[1][1]]
    print("\n[참고] 학습 구간에서 반등한 종목 vs 계속 빠진 종목의 '살 때' 평균")
    print(f"{'특징':<18}{'깔끔한 반등':>12}{'계속 하락':>12}")
    for col, label in CANDIDATES.items():
        a, b = tr.loc[tr.clean == 1, col].median(), tr.loc[tr.fall == 1, col].median()
        if np.isfinite(a) and np.isfinite(b):
            fmt = (lambda v: f"{v:,.0f}") if col in ("dollar_vol", "days_since_low", "rsi", "ins_cluster", "f_score") \
                else (lambda v: f"{v:+.1%}") if col not in ("whale",) else (lambda v: f"{v:.1f}")
            print(f"{label:<18}{fmt(a):>12}{fmt(b):>12}")

    print(f"\n[1단계] 학습(2005~2015): '좋은 쪽 20%' 의 깔끔한 반등 비율 − 나머지 (전반 / 후반). 둘 다 +3%p 이상이면 채택")
    print(f"{'요인':<18}{'좋은 쪽':>12}{'전반':>8}{'후반':>8}{'채택':>6}{'검증 반등차':>11}{'검증 하락차':>11}{'검증 1년차':>11}")
    chosen = {}
    for col, label in CANDIDATES.items():
        best = None
        for sign in (+1, -1):
            diffs = []
            for a, b in TRAIN_HALVES:
                x = df[(df.date >= a) & (df.date <= b)].dropna(subset=[col])
                if x.date.nunique() < 20:
                    diffs.append(np.nan)
                    continue
                m = good20(x, col, sign)
                diffs.append(x.clean[m].mean() - x.clean[~m].mean())
            if best is None or np.nansum(diffs) > np.nansum(best[1]):
                best = (sign, diffs)
        sign, diffs = best
        ok = all(np.isfinite(diffs)) and min(diffs) >= 0.03
        t = df[(df.date >= TEST[0]) & (df.date <= TEST[1])].dropna(subset=[col])
        m = good20(t, col, sign)
        if ok:
            chosen[col] = sign
        print(f"{label:<18}{'클수록' if sign > 0 else '작을수록':>12}{diffs[0]:>+8.1%}{diffs[1]:>+8.1%}{'O' if ok else '':>6}"
              f"{t.clean[m].mean() - t.clean[~m].mean():>+11.1%}{t.fall[m].mean() - t.fall[~m].mean():>+11.1%}"
              f"{t.r252[m].mean() - t.r252[~m].mean():>+11.1%}")
    print("채택:", ", ".join(f"{CANDIDATES[c]}({'클수록' if s > 0 else '작을수록'} 좋음)" for c, s in chosen.items()) or "없음")
    if not chosen:
        return

    t = df[(df.date >= TEST[0]) & (df.date <= TEST[1])].copy()
    t["rs"] = pd.concat([(t.groupby("date")[c].rank(pct=True) if s > 0 else 1 - t.groupby("date")[c].rank(pct=True))
                         for c, s in chosen.items()], axis=1).mean(axis=1)
    t["q"] = t.groupby("date")["rs"].rank(pct=True)
    print(f"\n[2단계] 검증(2016~2025): 채택 요인 평균 순위로 나눈 결과")
    print(f"{'그룹':<16}{'건수':>7}{'깔끔한 반등':>11}{'계속 하락':>10}{'+50% 규칙 평균':>14}{'1년 평균':>10}{'1년 중앙':>10}{'SPY 1년':>9}")
    for lab, m in [("상위 20%", t.q > .8), ("중간", (t.q > .2) & (t.q <= .8)), ("하위 20%", t.q <= .2), ("전체", t.q > -1)]:
        x = t[m]
        print(f"{lab:<16}{len(x):>7}{x.clean.mean():>11.0%}{x.fall.mean():>10.0%}{x.rule_ret.mean():>+14.1%}"
              f"{x.r252.mean():>+10.1%}{x.r252.median():>+10.1%}{x.spy252.median():>+9.1%}")
    print("\n[연도별] 상위 20% vs 하위 20%: 깔끔한 반등 비율 / 1년 중앙값")
    for y, x in t.groupby(t.date.dt.year):
        hi, lo = x[x.q > .8], x[x.q <= .2]
        print(f"  {y}: 상위 {hi.clean.mean():.0%} / {hi.r252.median():+.0%}  ·  하위 {lo.clean.mean():.0%} / {lo.r252.median():+.0%}")


if __name__ == "__main__":
    main()

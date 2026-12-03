"""하락 원인 구분: 업황 때문에 빠졌나(해결 가능) vs 회사 혼자의 문제인가(구조적).

  회사 매출 YoY 와 같은 섹터 회사들의 매출 YoY 중앙값(같은 분기)을 비교한다.
    업황형       : 회사 매출 감소(-5% 이하) + 섹터 중앙값도 감소(0% 미만) + 회사가 섹터보다 10%p 이상 나쁘지 않음
    회사 고유형  : 회사 매출 감소(-5% 이하) + (섹터는 증가 중이거나, 회사가 섹터보다 10%p 이상 나쁨)
    매출 유지    : 회사 매출 -5% 초과
  섹터는 현재 GICS 분류(상장폐지 종목은 분류 없음 → 제외).

  python -m research.cause
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from whale.universe import load_meta

OUT = Path(__file__).resolve().parent.parent / "data" / "long"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    meta = load_meta()
    rev = pd.read_pickle(OUT / "revenue.pkl").dropna(subset=["rev_yoy"])
    rev["sector"] = rev.ticker.map(meta["sector"])
    rev = rev.dropna(subset=["sector"])
    clip = rev.rev_yoy.clip(-0.9, 3)
    rev["sector_yoy"] = clip.groupby([rev.y, rev.q, rev.sector]).transform("median")
    rev["available"] = rev["available"].astype("datetime64[ns]")

    df = pd.read_pickle(OUT / "reversal.pkl")
    df = df[(df.date >= "2009-07-01") & (df.date <= "2025-11-30")].copy()
    df["date"] = df["date"].astype("datetime64[ns]")
    df = pd.merge_asof(df.sort_values("date"), rev[["ticker", "available", "rev_yoy", "sector_yoy", "sector"]]
                       .sort_values("available"), left_on="date", right_on="available", by="ticker",
                       tolerance=pd.Timedelta(days=200))
    gap = df.rev_yoy - df.sector_yoy
    grp = pd.Series("정보 없음", index=df.index)
    grp[df.rev_yoy > -0.05] = "매출 유지"
    down = df.rev_yoy <= -0.05
    grp[down & (df.sector_yoy < 0) & (gap > -0.10)] = "업황형 (섹터도 같이 감소)"
    grp[down & ((df.sector_yoy >= 0) | (gap <= -0.10))] = "회사 고유형 (혼자 감소)"
    df["grp"] = grp
    df["crash"] = df.min_dn <= -0.5
    df["rule"] = df["x:+50% 목표 · 최대 1년"] - 0.003
    order = ["업황형 (섹터도 같이 감소)", "회사 고유형 (혼자 감소)", "매출 유지"]

    def table(x, title):
        print(f"\n[{title}]")
        print(f"{'그룹':<26}{'건수':>7}{'반토막':>8}{'+50%도달':>9}{'1년 중앙':>9}{'SPY 중앙':>9}{'+50%규칙':>9}")
        for g in order:
            y = x[x.grp == g]
            if len(y) >= 50:
                print(f"{g:<26}{len(y):>7}{y.crash.mean():>8.0%}{(y.max_up >= .5).mean():>9.0%}{y.r252.median():>+9.1%}"
                      f"{y.spy252.median():>+9.1%}{y.rule.mean():>+9.1%}")

    tr, te = df[df.date < "2017-01-01"], df[df.date >= "2017-01-01"]
    table(tr, "학습 2009.7~2016")
    table(te, "검증 2017~2025 (처음 보는 기간)")
    table(te[te.in_sp500], "검증 · S&P500 대형주")
    for st in ["하락 추세", "상승 전환 직후", "상승 지속"]:
        table(te[te.state == st], f"검증 · 시장 {st}")
    per = te[te.grp.isin(order[:2])].groupby(["date", "grp"]).r252.mean().unstack()
    if per.shape[1] == 2:
        diff = (per[order[0]] - per[order[1]]).dropna()
        print(f"\n같은 날 비교 (검증): 업황형 − 회사 고유형, 1년 수익 평균 차이 {diff.mean():+.1%} · 앞선 날 {(diff > 0).mean():.0%} "
              f"({len(diff)}일) · 연도별 " + " ".join(f"{y}:{v:+.0%}" for y, v in diff.groupby(diff.index.year).mean().items()))
    print("\n검증 구간 업황형의 섹터 분포:", te[te.grp == order[0]].sector.value_counts().head(6).to_dict())


if __name__ == "__main__":
    main()

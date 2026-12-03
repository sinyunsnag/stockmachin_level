"""바닥권 필터 통과 종목 안에서 '어떤 요인이 20년 내내 통했는가'를 검증한다.

후보는 학계에서 이미 알려진 요인만 쓴다 (새로 찾아낸 조합이 아님 → 데이터 마이닝 위험을 줄임).
판정 기준: 표본 외 4개 구간(2005-09, 2010-14, 2015-19, 2020-24.9) 모두에서 같은 부호여야 '일관'.

  python -m research.long_factors
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research.fundamentals import attach as attach_fund
from research.insiders import attach as attach_ins

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
PERIODS = [("05-09", "2005-01-01", "2009-12-31"), ("10-14", "2010-01-01", "2014-12-31"),
           ("15-19", "2015-01-01", "2019-12-31"), ("20-24.9", "2020-01-01", "2024-09-30"),
           ("24.10~", "2024-10-01", "2030-01-01")]
# (컬럼, 설명, 기대 부호)
FACTORS = [
    ("total", "현재 총점", +1), ("whale", "고래 매집 점수", +1),
    ("f_score", "재무 건전성 점수(0~5)", +1), ("cfo_a", "영업현금흐름/자산", +1), ("roa", "ROA", +1),
    ("accruals", "발생액(낮을수록 좋음)", -1), ("leverage", "부채비율", -1), ("d_roa", "ROA 개선", +1),
    ("ins_cluster", "내부자 매수 인원(90일)", +1),
    ("mom_12_1", "12-1개월 모멘텀", +1), ("ret20", "최근 20일 수익(반전)", -1), ("rs60", "60일 상대강도", +1),
    ("vol", "변동성(ATR/가격)", -1), ("drawdown", "고점 대비 하락폭", +1), ("above_low", "저점 대비 반등폭", +1),
    ("days_since_low", "신저가 이후 경과일", +1), ("dollar_vol", "거래대금(규모)", +1), ("rsi", "RSI", +1),
]


def load() -> pd.DataFrame:
    sig = pd.read_pickle(OUT / "signals.pkl").dropna(subset=["fwd60"])
    sig = attach_fund(sig, pd.read_pickle(OUT / "fundamentals.pkl"))
    sig = attach_ins(sig, pd.read_pickle(OUT / "insider_buys.pkl"))
    sig["ex"] = sig.fwd60 - sig.spy60
    return sig


def ic_by_period(sig: pd.DataFrame, col: str) -> list[float]:
    out = []
    for _, a, b in PERIODS:
        x = sig[(sig.date >= a) & (sig.date <= b)].dropna(subset=[col])
        vals = [g[col].rank().corr(g["ex"].rank()) for _, g in x.groupby("date") if len(g) >= 15 and g[col].nunique() > 1]
        out.append(float(np.nanmean(vals)) if vals else np.nan)
    return out


def spread_by_period(sig: pd.DataFrame, col: str) -> list[float]:
    """날짜별 상위 1/3 - 하위 1/3 의 60일 수익률 차이 평균."""
    out = []
    for _, a, b in PERIODS:
        x = sig[(sig.date >= a) & (sig.date <= b)].dropna(subset=[col])
        vals = []
        for _, g in x.groupby("date"):
            if len(g) < 15 or g[col].nunique() < 3:
                continue
            r = g[col].rank(pct=True)
            hi, lo = g.fwd60[r > 2 / 3], g.fwd60[r <= 1 / 3]
            if len(hi) and len(lo):
                vals.append(hi.mean() - lo.mean())
        out.append(float(np.mean(vals)) if vals else np.nan)
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sig = load()
    print(f"필터 통과 신호 {len(sig):,}건 · 재무 데이터 있음 {sig.f_score.notna().mean():.0%} · "
          f"내부자 매수 있음 {(sig.ins_cluster > 0).mean():.1%}")
    names = [p[0] for p in PERIODS]
    print(f"\n[순위상관 IC] 요인 vs 60일 초과수익 (날짜별 평균). '일관' = 표본 외 4구간 부호 동일")
    print(f"{'요인':<26}" + "".join(f"{n:>9}" for n in names) + f"{'일관':>6}{'기대와':>7}")
    keep = []
    for col, label, sign in FACTORS:
        ic = ic_by_period(sig, col)
        oos = [v for v in ic[:4] if np.isfinite(v)]
        consistent = len(oos) >= 3 and (all(v > 0 for v in oos) or all(v < 0 for v in oos))
        match = consistent and np.sign(np.mean(oos)) == sign
        if consistent:
            keep.append(col)
        print(f"{label:<26}" + "".join(f"{v:>+9.3f}" for v in ic) + f"{'O' if consistent else '':>6}{'일치' if match else '':>7}")

    print(f"\n[상위1/3 - 하위1/3 수익 차이] 60일, 날짜별 평균")
    print(f"{'요인':<26}" + "".join(f"{n:>9}" for n in names))
    for col, label, _ in FACTORS:
        sp = spread_by_period(sig, col)
        print(f"{label:<26}" + "".join(f"{v:>+9.1%}" for v in sp))

    print("\n[내부자 집중 매수] 필터 통과 종목 중 (표본 외 ~2024.9)")
    o = sig[sig.date < "2024-10-01"]
    for name, m in [("매수 없음", o.ins_cluster == 0), ("1명", o.ins_cluster == 1), ("2명 이상", o.ins_cluster >= 2),
                    ("3명 이상", o.ins_cluster >= 3)]:
        x = o[m]
        per = [x[(x.date >= a) & (x.date <= b)].ex.mean() for _, a, b in PERIODS[:4]]
        print(f"  {name:<8} 평균 {x.fwd60.mean():+.1%} · 초과 {x.ex.mean():+.1%} · 중앙값 {x.fwd60.median():+.1%} · 승률 {(x.fwd60 > 0).mean():.0%} · "
              f"하위10% {x.fwd60.quantile(.1):+.1%} ({len(x):,}건) · 구간별 초과 " + " ".join(f"{v:+.1%}" for v in per))

    print("\n[재무 건전성 점수별] 필터 통과 종목 중 (표본 외 ~2024.9, 재무 데이터 있는 2009년 이후)")
    for sc in range(6):
        x = o[o.f_score == sc]
        if len(x) < 100:
            continue
        per = [x[(x.date >= a) & (x.date <= b)].ex.mean() for _, a, b in PERIODS[1:4]]
        print(f"  {sc}점  평균 {x.fwd60.mean():+.1%} · 초과 {x.ex.mean():+.1%} · 중앙값 {x.fwd60.median():+.1%} · 승률 {(x.fwd60 > 0).mean():.0%} · "
              f"하위10% {x.fwd60.quantile(.1):+.1%} ({len(x):,}건) · 구간별 초과 " + " ".join(f"{v:+.1%}" for v in per))
    sig.to_pickle(OUT / "signals_plus.pkl")


if __name__ == "__main__":
    main()

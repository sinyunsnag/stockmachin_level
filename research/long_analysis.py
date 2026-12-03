"""장기 신호 테이블 분석: 기간·시장 국면별 성과, 유의성, 손절 규칙, 요인별 안정성.

  python -m research.long_analysis [--pit] [--top 10]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
MIN_RAW = 44.0          # 실제 추천 기준 (100점 환산 55점 = 원점수 44)
COST = 0.003            # 왕복 거래비용 가정 (수수료 + 슬리피지)
IN_SAMPLE = pd.Timestamp("2024-10-01")
PERIODS = [("2005-2009", "2005", "2009"), ("2010-2014", "2010", "2014"), ("2015-2019", "2015", "2019"),
           ("2020-2024.9", "2020", "2024-09"), ("2024.10~ (공식을 만든 기간)", "2024-10", "2030")]
FACTORS = ["s_ad", "s_cmf", "s_obv", "s_udr", "s_mature", "s_disc", "s_vcp", "whale", "bottom", "total"]


def boot_ci(x: np.ndarray, block: int = 6, n: int = 4000, seed: int = 0) -> tuple[float, float, float]:
    """보유 기간이 겹치는 날짜별 시계열의 평균에 대한 블록 부트스트랩 95% 구간과 p(평균<=0)."""
    x = x[np.isfinite(x)]
    if len(x) < block * 3:
        return np.nan, np.nan, np.nan
    rng = np.random.default_rng(seed)
    k = int(np.ceil(len(x) / block))
    starts = rng.integers(0, len(x) - block + 1, size=(n, k))
    means = np.array([np.concatenate([x[s:s + block] for s in row])[:len(x)].mean() for row in starts])
    lo, hi = np.quantile(means, [0.025, 0.975])
    return lo, hi, float((means <= 0).mean())


def by_date(sig: pd.DataFrame, uni: pd.DataFrame, top: int, col: str = "fwd60") -> pd.DataFrame:
    """날짜별: 전략 상위 N 평균, 필터 통과 평균, 유니버스 평균, SPY."""
    s = sig[np.isfinite(sig[col])]
    passed = s.groupby("date")[col].mean().rename("filter")
    n_pass = s.groupby("date").size().rename("n_filter")
    elig = s[s.total >= MIN_RAW].sort_values(["date", "total", "ticker"], ascending=[True, False, True])
    topn = elig.groupby("date").head(top)
    strat = topn.groupby("date")[col].mean().rename("top")
    n_top = topn.groupby("date").size().rename("n_top")
    d = uni.set_index("date").join([strat, n_top, passed, n_pass])
    return d


def table(d: pd.DataFrame, uni_col: str, label: str) -> None:
    print(f"\n[{label}] 60거래일 보유, 날짜별 평균의 평균 (괄호: 신호일 수)")
    print(f"{'기간':<28}{'전략상위':>9}{'필터만':>9}{'유니버스':>9}{'SPY':>8}{'전략-SPY':>10}{'전략-필터':>10}{'승률(일)':>9}")
    for name, a, b in PERIODS + [("전체", "2005", "2030"), ("표본 외 전체 (~2024.9)", "2005", "2024-09")]:
        x = d.loc[a:b].dropna(subset=["spy60"])
        if x.empty:
            continue
        t = x["top"].fillna(0.0)          # 추천 종목이 없는 날은 현금(0%)으로 본다
        print(f"{name:<28}{t.mean():>+9.1%}{x['filter'].mean():>+9.1%}{x[uni_col].mean():>+9.1%}"
              f"{x['spy60'].mean():>+8.1%}{(t - x['spy60']).mean():>+10.1%}"
              f"{(x['top'] - x['filter']).mean():>+10.1%}{(x['top'].dropna() > 0).mean():>9.0%}  ({len(x)})")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--pit", action="store_true", help="그 시점 지수 구성 종목만")
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()
    sig = pd.read_pickle(OUT / "signals.pkl")
    uni = pd.read_pickle(OUT / "universe.pkl")
    if a.pit:
        sig = sig[sig.in_index]
    uni_col = "pit60" if a.pit else "all60"
    print(f"신호 {len(sig):,}건, 종목 {sig.ticker.nunique()}, {sig.date.min():%Y-%m}~{sig.date.max():%Y-%m} "
          f"({'시점 구성 종목만' if a.pit else '전체'}) · 보유 중 시세 끊김 {sig.delisted.mean():.1%}")

    d = by_date(sig, uni, a.top)
    table(d, uni_col, "기간별")

    oos = d.loc[:"2024-09"].dropna(subset=["spy60"])
    print("\n[연도별] 전략 상위 / SPY / 차이 (표본 외 구간)")
    yr = oos.assign(top=oos["top"].fillna(0)).groupby(oos.index.year)[["top", "filter", "spy60"]].mean()
    yr["diff"] = yr["top"] - yr["spy60"]
    print(yr.map(lambda v: f"{v:+.1%}").to_string())
    print(f"전략이 SPY를 이긴 해: {(yr['diff'] > 0).sum()}/{len(yr)} · 필터만보다 나은 해: {(yr['top'] > yr['filter']).sum()}/{len(yr)}")

    print("\n[시장 국면별] (표본 외 구간, 신호일의 SPY 상태)")
    for name, m in [("SPY 200일선 위", oos.spy_above_200), ("SPY 200일선 아래", ~oos.spy_above_200),
                    ("SPY 고점 대비 -10% 이상 하락 중", oos.spy_dd >= 0.10), ("SPY 고점 대비 -20% 이상 하락 중", oos.spy_dd >= 0.20)]:
        x = oos[m]
        if len(x) < 5:
            continue
        t = x["top"].fillna(0)
        print(f"  {name:<28} 전략 {t.mean():+.1%} · 필터만 {x['filter'].mean():+.1%} · SPY {x['spy60'].mean():+.1%} · "
              f"전략 하위10% 날 {t.quantile(.1):+.1%} · 전략-SPY {(t - x['spy60']).mean():+.1%} ({len(x)}일)")

    print("\n[유의성] 날짜별 초과수익 평균의 블록 부트스트랩 95% 구간 (표본 외 구간)")
    t = oos["top"].fillna(0)
    for name, x in [("전략 - SPY", t - oos["spy60"]), ("전략 - 필터만", oos["top"] - oos["filter"]),
                    ("필터만 - 유니버스", oos["filter"] - oos[uni_col]),
                    (f"전략 - SPY - 비용 {COST:.1%}", t - oos["spy60"] - COST)]:
        v = x.dropna().to_numpy()
        lo, hi, p = boot_ci(v)
        print(f"  {name:<24} 평균 {v.mean():+.2%}  95% 구간 [{lo:+.2%}, {hi:+.2%}]  p(<=0) {p:.3f}")

    print("\n[종목 단위 분포] 전략 상위 종목 (표본 외 구간)")
    elig = sig[(sig.total >= MIN_RAW) & (sig.date < IN_SAMPLE)].sort_values(["date", "total"], ascending=[True, False])
    topn = elig.groupby("date").head(a.top).dropna(subset=["fwd60"])
    for name, col in [("그냥 60일 보유", "fwd60"), ("손절만 적용", "stop60"), ("손절 + 2R 목표가", "stoptgt60")]:
        v = topn[col].dropna()
        print(f"  {name:<18} 평균 {v.mean():+.1%} · 중앙값 {v.median():+.1%} · 승률 {(v > 0).mean():.0%} · "
              f"하위10% {v.quantile(.1):+.1%} · 하위1% {v.quantile(.01):+.1%} · 최악 {v.min():+.1%} ({len(v):,}건)")
    hit = (topn["stop60"] < topn["fwd60"] - 1e-9) | ((topn["stop60"] <= -topn["risk"] + 1e-6))
    print(f"  손절에 걸린 비율 {(topn['stop60'] <= -topn['risk'] * 0.999).mean():.0%} · "
          f"그중 60일 뒤 종가가 진입가보다 높았던 비율 "
          f"{(topn.loc[topn['stop60'] <= -topn['risk'] * 0.999, 'fwd60'] > 0).mean():.0%}")
    del hit
    print("  시장 국면별 손절 효과 (평균: 보유 → 손절만):")
    reg = topn.join(uni.set_index("date")[["spy_above_200"]], on="date")
    for name, m in [("SPY 200일선 위", reg.spy_above_200), ("SPY 200일선 아래", ~reg.spy_above_200)]:
        x = reg[m]
        print(f"    {name}: {x.fwd60.mean():+.1%} → {x.stop60.mean():+.1%} · 하위10% {x.fwd60.quantile(.1):+.1%} → "
              f"{x.stop60.quantile(.1):+.1%} ({len(x):,}건)")

    print("\n[셋업 유형별] 필터 통과 종목 전체 (표본 외 구간)")
    s = sig[(sig.date < IN_SAMPLE)].dropna(subset=["fwd60"])
    g = s.assign(ex=s.fwd60 - s.spy60).groupby("setup").agg(
        n=("ex", "size"), mean=("fwd60", "mean"), median=("fwd60", "median"), excess=("ex", "mean"),
        win=("fwd60", lambda v: (v > 0).mean()), p10=("fwd60", lambda v: v.quantile(.1)))
    print(g.to_string(formatters={c: "{:+.1%}".format for c in ("mean", "median", "excess", "p10")} | {"win": "{:.0%}".format}))

    print("\n[요인별 안정성] 필터 통과 종목 안에서 요인 점수와 60일 초과수익의 순위상관 (날짜별 평균)")
    s = sig.dropna(subset=["fwd60"]).assign(ex=lambda x: x.fwd60 - x.spy60)
    rows = {}
    for name, p0, p1 in PERIODS:
        x = s[(s.date >= p0) & (s.date <= pd.Timestamp(p1) + pd.offsets.MonthEnd(0) if len(p1) > 4 else
              (s.date >= p0) & (s.date <= f"{p1}-12-31"))]
        ic = {}
        for fct in FACTORS:
            vals = [g[fct].rank().corr(g["ex"].rank()) for _, g in x.groupby("date") if len(g) >= 15]
            ic[fct] = np.nanmean(vals) if vals else np.nan
        rows[name[:12]] = ic
    print(pd.DataFrame(rows).map(lambda v: f"{v:+.3f}").to_string())

    print("\n[점수 5분위] 필터 통과 종목을 날짜별로 총점 5등분 (표본 외 구간, 60일 평균 수익)")
    x = s[s.date < IN_SAMPLE].copy()
    x["q"] = x.groupby("date")["total"].transform(lambda v: pd.qcut(v.rank(method="first"), 5, labels=False) if len(v) >= 15 else np.nan)
    q = x.dropna(subset=["q"]).groupby("q").agg(mean=("fwd60", "mean"), median=("fwd60", "median"),
                                                 excess=("ex", "mean"), win=("fwd60", lambda v: (v > 0).mean()),
                                                 p10=("fwd60", lambda v: v.quantile(.1)), n=("ex", "size"))
    q.index = [f"{int(i) + 1}분위" + (" (낮음)" if i == 0 else " (높음)" if i == 4 else "") for i in q.index]
    print(q.to_string(formatters={c: "{:+.1%}".format for c in ("mean", "median", "excess", "p10")} | {"win": "{:.0%}".format}))


if __name__ == "__main__":
    main()

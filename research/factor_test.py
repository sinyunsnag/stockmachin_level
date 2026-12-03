"""전체 유니버스 요인 검증 + 월간 리밸런싱 전략 시뮬레이션.

통과 기준 (미리 정함)
  1. 요인: 4개 구간(05-09, 10-14, 15-19, 20-26) 모두에서 상위 20% 가 유니버스 평균을 이길 것.
  2. 전략: 왕복 비용 0.3% 를 빼고 4개 구간 중 3개 이상에서 SPY 를 이기고, 전체 기간 초과수익의 t값 2 이상.

  python -m research.factor_test [--sp500]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
PERIODS = [("05-09", "2005", "2009"), ("10-14", "2010", "2014"), ("15-19", "2015", "2019"), ("20-26", "2020", "2026")]
COST = 0.003
# (컬럼, 설명, 방향: +1 클수록 좋음)
FACTORS = [
    ("mom_12_1", "12-1개월 모멘텀", +1), ("mom_6_1", "6-1개월 모멘텀", +1), ("hi52", "52주 고가 근접", +1),
    ("trend200", "200일선 대비 위치", +1), ("ret_1m", "최근 1개월 수익(반전)", -1),
    ("vol126", "변동성(낮을수록)", -1), ("beta", "베타(낮을수록)", -1),
    ("roa", "ROA", +1), ("cfo_a", "영업현금흐름/자산", +1), ("accruals", "발생액(낮을수록)", -1),
    ("leverage", "부채비율(낮을수록)", -1), ("f_score", "재무 건전성 점수", +1), ("dv", "거래대금(작을수록)", -1),
]
STRATS = {
    "모멘텀": ["mom_12_1"],
    "모멘텀+저변동": ["mom_12_1", "vol126"],
    "모멘텀+수익성": ["mom_12_1", "roa", "cfo_a"],
    "모멘텀+저변동+수익성": ["mom_12_1", "vol126", "roa", "cfo_a"],
    "저변동+수익성": ["vol126", "roa", "cfo_a"],
}
SIGN = {c: s for c, _, s in FACTORS}


def pct_rank(p: pd.DataFrame, col: str) -> pd.Series:
    return p.groupby("date")[col].rank(pct=True) if SIGN[col] > 0 else 1 - p.groupby("date")[col].rank(pct=True)


def factor_table(p: pd.DataFrame, hold: int) -> None:
    f = f"fwd{hold}"
    print(f"\n[요인별] 상위 20% − 유니버스 평균 / 상위 20% − 하위 20% ({hold}거래일, 날짜별 평균). 통과 = 4구간 모두 유니버스 초과")
    print(f"{'요인':<22}" + "".join(f"{n:>16}" for n, _, _ in PERIODS) + f"{'전체':>16}{'통과':>6}")
    for col, label, _ in FACTORS:
        x = p.dropna(subset=[col, f]).copy()
        x["r"] = pct_rank(x, col)
        g = x.groupby("date")
        top = x[x.r > 0.8].groupby("date")[f].mean()
        bot = x[x.r <= 0.2].groupby("date")[f].mean()
        d = pd.DataFrame({"top_u": top - g[f].mean(), "ls": top - bot}).dropna()
        cells, ok = [], True
        for _, a, b in PERIODS:
            y = d.loc[a:b]
            if len(y) < 12:
                cells.append(f"{'-':>16}")
                continue
            ok &= y.top_u.mean() > 0
            cells.append(f"{y.top_u.mean():>+7.2%} /{y.ls.mean():>+7.2%}")
        print(f"{label:<22}" + "".join(cells) + f"{d.top_u.mean():>+7.2%} /{d.ls.mean():>+7.2%}{'O' if ok else '':>6}")


def simulate(p: pd.DataFrame, cols: list[str], top: int, trend: bool) -> pd.DataFrame:
    """월간(21거래일) 리밸런싱. 반환: 날짜별 전략 수익(비용 차감)·SPY·회전율."""
    x = p.dropna(subset=["fwd21"]).copy()
    x["score"] = pd.concat([pct_rank(x, c) for c in cols], axis=1).mean(axis=1, skipna=False)
    x = x.dropna(subset=["score"])
    rows, prev = [], set()
    for d, g in x.groupby("date"):
        if trend and not g["spy_above_200"].iat[0]:
            cur, gross = set(), 0.0                      # 시장이 200일선 아래면 현금
        else:
            pick = g.nlargest(top, "score")
            cur, gross = set(pick.ticker), pick.fwd21.mean()
        turnover = len(cur ^ prev) / (2 * top) if (cur or prev) else 0.0
        rows.append((d, gross - COST * turnover, g["spy21"].iat[0], turnover, g.fwd21.mean()))
        prev = cur
    return pd.DataFrame(rows, columns=["date", "ret", "spy", "turnover", "universe"]).set_index("date")


def stats(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    years = len(r) * 21 / 252
    return dict(cagr=eq.iat[-1] ** (1 / years) - 1, vol=r.std() * np.sqrt(12),
                mdd=(eq / eq.cummax() - 1).min(), worst=r.min())


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--sp500", action="store_true", help="그 시점 S&P 500 구성 종목만 (편출 이력이 가장 긴 지수)")
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    p = pd.read_pickle(OUT / "panel.pkl")
    if a.sp500:
        p = p[p.in_sp500]
    per = p.groupby("date").size()
    print(f"유니버스: {'S&P 500 시점 구성 종목' if a.sp500 else 'S&P 1500 시점 구성 종목'} · 날짜 {len(per)} · 날짜당 {int(per.median())}종목")
    factor_table(p, 21)
    factor_table(p, 63)

    print(f"\n[전략 시뮬레이션] 상위 {a.top}종목 동일비중, 21거래일마다 교체, 왕복 비용 {COST:.1%} 차감")
    print(f"{'전략':<26}{'연수익':>8}{'SPY':>8}{'변동성':>8}{'최대낙폭':>9}{'SPY낙폭':>9}{'최악월':>8}{'t값':>6}{'회전율':>7}  구간별 연환산 초과수익")
    out = {}
    for name, cols in STRATS.items():
        for trend in (False, True):
            s = simulate(p, cols, a.top, trend)
            st, sp = stats(s.ret), stats(s.spy)
            ex = s.ret - s.spy
            t = ex.mean() / ex.std() * np.sqrt(len(ex))
            per_ex = [(stats(s.loc[x:y].ret)["cagr"] - stats(s.loc[x:y].spy)["cagr"]) for _, x, y in PERIODS]
            label = name + (" +추세필터" if trend else "")
            out[label] = s
            print(f"{label:<26}{st['cagr']:>+8.1%}{sp['cagr']:>+8.1%}{st['vol']:>8.1%}{st['mdd']:>9.1%}{sp['mdd']:>9.1%}"
                  f"{st['worst']:>8.1%}{t:>6.2f}{s.turnover.mean():>7.0%}  " + " ".join(f"{v:+.1%}" for v in per_ex)
                  + f"  (이긴 구간 {sum(v > 0 for v in per_ex)}/4)")
    s = out["모멘텀"]
    u = stats(s.universe)
    print(f"\n참고: 유니버스 동일비중 연수익 {u['cagr']:+.1%} · 최대낙폭 {u['mdd']:.1%} "
          f"(SPY 보다 높으면 생존 편향·소형주 효과가 섞여 있다는 뜻)")
    pd.to_pickle(out, OUT / "strategy_returns.pkl")


if __name__ == "__main__":
    main()

"""'4개 중 1개' 걸러내기: 바닥권 '크게 움직일 종목' 중 1년 안에 반토막 나는 종목을 미리 구분할 수 있는가.

  대상: 바닥권 필터 통과 + 움직임 점수 상위 30% (실제로 살 후보군)
  목표: crash = 1년 안에 진입가 대비 -50% 이하를 경험 / loss = '+50% 매도 · 최대 1년' 규칙의 결과가 손실
  방법: 2005~2015 에서 요인별로 '가장 나쁜 20%' 의 crash 확률이 나머지보다 학습 전·후반 모두 높으면 채택(방향 포함).
        2016~2025 에서 처음으로, 채택 요인 중 하나라도 '가장 나쁜 20%' 에 걸리는 종목을 빼면 어떻게 되는지 본다.

  python -m research.losers
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from whale.bottom import FACTORS

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
TRAIN_HALVES = [("2005-01-01", "2010-06-30"), ("2010-07-01", "2015-12-31")]
TEST = ("2016-01-01", "2025-11-30")
RULE = "x:+50% 목표 · 최대 1년"
COST = 0.003
# (컬럼, 설명) — 방향은 학습 구간에서 정한다
CANDIDATES = {
    "leverage": "부채비율", "cfo_a": "영업현금흐름/자산", "roa": "ROA", "accruals": "발생액", "f_score": "재무 건전성",
    "d_roa": "ROA 변화", "d_lev": "부채비율 변화", "ins_cluster": "내부자 매수 인원", "sue": "최근 실적 서프라이즈",
    "ear": "최근 실적 발표일 반응", "ret20": "최근 20일 수익", "ret60": "최근 60일 수익", "mom_12_1": "12-1개월 모멘텀",
    "vol": "변동성", "drawdown": "고점 대비 하락폭", "above_low": "저점 대비 반등폭", "dollar_vol": "거래대금",
    "days_since_low": "신저가 이후 경과일", "whale": "고래 매집", "rsi": "RSI",
}


def load() -> pd.DataFrame:
    df = pd.read_pickle(OUT / "reversal.pkl")
    w = pd.read_pickle(OUT / "winners.pkl")[["date", "ticker", "sue", "ear", "d_lev"]] \
        if "d_lev" not in df.columns else None
    if w is not None:
        df = df.merge(w, on=["date", "ticker"], how="left", suffixes=("", "_w"))
    df = df[df.date <= "2025-11-30"].copy()
    g = df.groupby("date")
    df["ms"] = pd.concat([g[c].rank(pct=True) if s > 0 else 1 - g[c].rank(pct=True) for c, s in FACTORS.items()],
                         axis=1).mean(axis=1)
    df = df[df.groupby("date")["ms"].rank(pct=True) > 0.7].copy()
    df["crash"] = (df.min_dn <= -0.5).astype(float)
    df["rule_ret"] = df[RULE] - COST
    df["loss"] = (df.rule_ret < 0).astype(float)
    return df


def worst20(df: pd.DataFrame, col: str, sign: int) -> pd.Series:
    """날짜별로 그 요인이 '나쁜 쪽' 20% 인지. sign=+1 이면 값이 클수록 나쁨."""
    r = df.groupby("date")[col].rank(pct=True)
    return (r > 0.8) if sign > 0 else (r <= 0.2)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    df = load()
    print(f"후보군(움직임 상위 30%) {len(df):,}건 · 1년 안 반토막 {df.crash.mean():.0%} · '+50% 매도' 규칙 손실 {df.loss.mean():.0%}")
    print(f"\n[1단계] 학습(2005~2015): '나쁜 쪽 20%' 의 반토막 확률 − 나머지 (전반 / 후반). 둘 다 +3%p 이상이면 채택")
    print(f"{'요인':<18}{'방향':>10}{'전반':>8}{'후반':>8}{'채택':>6}{'검증 반토막차':>13}{'검증 손실차':>11}")
    chosen = {}
    for col, label in CANDIDATES.items():
        if col not in df or df[col].notna().mean() < 0.3:
            continue
        best = None
        for sign in (+1, -1):
            diffs = []
            for a, b in TRAIN_HALVES:
                x = df[(df.date >= a) & (df.date <= b)].dropna(subset=[col])
                if x.date.nunique() < 20:
                    diffs.append(np.nan)
                    continue
                m = worst20(x, col, sign)
                diffs.append(x.crash[m].mean() - x.crash[~m].mean())
            if best is None or np.nansum(diffs) > np.nansum(best[1]):
                best = (sign, diffs)
        sign, diffs = best
        ok = all(np.isfinite(diffs)) and min(diffs) >= 0.03
        t = df[(df.date >= TEST[0]) & (df.date <= TEST[1])].dropna(subset=[col])
        m = worst20(t, col, sign)
        dc, dl = t.crash[m].mean() - t.crash[~m].mean(), t.loss[m].mean() - t.loss[~m].mean()
        if ok:
            chosen[col] = sign
        d = "클수록 나쁨" if sign > 0 else "작을수록 나쁨"
        print(f"{label:<18}{d:>10}{diffs[0]:>+8.1%}{diffs[1]:>+8.1%}{'O' if ok else '':>6}{dc:>+13.1%}{dl:>+11.1%}")
    print("채택:", ", ".join(f"{CANDIDATES[c]}({'클수록' if s > 0 else '작을수록'} 나쁨)" for c, s in chosen.items()) or "없음")

    t = df[(df.date >= TEST[0]) & (df.date <= TEST[1])].copy()
    flag = pd.Series(False, index=t.index)
    for c, s in chosen.items():
        flag |= worst20(t.dropna(subset=[c]), c, s).reindex(t.index, fill_value=False)
    print(f"\n[2단계] 검증(2016~2025, 처음 보는 기간): 채택 요인 중 하나라도 '나쁜 쪽 20%' 면 제외")
    print(f"{'그룹':<22}{'건수':>7}{'반토막':>8}{'규칙 손실':>10}{'규칙 평균':>10}{'규칙 중앙':>10}{'1년 보유 평균':>13}")

    def row(lab, x):
        print(f"{lab:<22}{len(x):>7}{x.crash.mean():>8.0%}{x.loss.mean():>10.0%}{x.rule_ret.mean():>+10.1%}"
              f"{x.rule_ret.median():>+10.1%}{x.r252.mean():>+13.1%}")
    row("후보군 전체", t)
    row("걸러낸 뒤 남은 종목", t[~flag])
    row("걸러진 종목", t[flag])
    print("\n[연도별] 반토막 비율: 남은 종목 vs 걸러진 종목")
    for y, x in t.groupby(t.date.dt.year):
        f = flag.loc[x.index]
        print(f"  {y}: 남음 {x.crash[~f].mean():.0%} ({(~f).sum()}) · 걸러짐 {x.crash[f].mean():.0%} ({f.sum()}) · "
              f"규칙 평균 {x.rule_ret[~f].mean():+.1%} vs {x.rule_ret[f].mean():+.1%}")


if __name__ == "__main__":
    main()

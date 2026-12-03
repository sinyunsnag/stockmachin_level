"""바닥권 종목 중 '크게 오를 종목'을 미리 구분할 수 있는가 + 언제 파는 게 좋은가.

방법 (과적합 방지)
  1. 후보 요인은 미리 정한 24개 (가격·거래량·재무·내부자·실적). 새로 만든 조합은 쓰지 않는다.
  2. 학습 구간(2005~2015)에서만 요인을 고르고 방향을 정한다:
     날짜별 5분위로 나눠 '1년 안에 +50% 도달 확률'의 상위−하위 차이가 학습 구간 전·후반 모두 같은 부호인 요인만 채택.
  3. 채택 요인의 순위 평균으로 점수를 만들고, 검증 구간(2016~2025)에서 처음 평가한다.
  4. 매도 규칙도 미리 정한 6개만 비교한다.

  python -m research.winners
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
TRAIN = ("2005-01-01", "2015-12-31")
TRAIN_HALVES = [("2005-01-01", "2010-06-30"), ("2010-07-01", "2015-12-31")]
TEST = ("2016-01-01", "2025-11-30")
COST = 0.003
FEATURES = {
    "total": "현재 총점", "whale": "고래 매집", "s_disc": "할인 폭 점수", "s_mature": "바닥 성숙 점수",
    "s_vcp": "변동성 수축", "drawdown": "고점 대비 하락폭", "above_low": "저점 대비 반등폭",
    "days_since_low": "신저가 이후 경과일", "ret20": "최근 20일 수익", "ret60": "최근 60일 수익",
    "rs60": "60일 상대강도", "mom_12_1": "12-1개월 모멘텀", "vol": "변동성(ATR/가격)", "rsi": "RSI",
    "dollar_vol": "거래대금", "f_score": "재무 건전성", "roa": "ROA", "cfo_a": "영업현금흐름/자산",
    "accruals": "발생액", "leverage": "부채비율", "ins_cluster": "내부자 매수 인원", "sue": "최근 실적 서프라이즈",
    "ear": "최근 실적 발표일 반응", "pre_ear_drift": "실적 후 주가 흐름",
}


def paths(sig: pd.DataFrame) -> pd.DataFrame:
    """신호별 1년 경로 통계 + 매도 규칙별 수익률."""
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    cal = data["SPY"].index
    spy_o, spy_c = data["SPY"]["Open"], data["SPY"]["Close"]
    loc = {d: cal.get_loc(d) for d in sig.date.unique()}
    out = []
    for t, g in sig.groupby("ticker"):
        df = data[t].reindex(cal)
        o, h, c = df["Open"].to_numpy(), df["High"].to_numpy(), df["Close"].to_numpy()
        last_valid = np.where(np.isfinite(c))[0]
        for idx, d in zip(g.index, g.date):
            gi = loc[d]
            if gi + 253 >= len(cal) or not np.isfinite(o[gi + 1]) or o[gi + 1] <= 0:
                continue
            e = o[gi + 1]
            cc = c[gi + 1: gi + 253].copy()
            hh = h[gi + 1: gi + 253].copy()
            # 시세가 끊기면(상폐·인수) 마지막 종가로 고정
            lv = last_valid[last_valid <= gi + 252]
            if len(lv) and lv[-1] < gi + 252:
                cut = lv[-1] - gi
                cc[cut:] = c[lv[-1]]
                hh[cut:] = c[lv[-1]]
            cc = pd.Series(cc).ffill().to_numpy()
            hh = np.where(np.isfinite(hh), hh, cc)
            r = cc / e - 1
            up = hh / e - 1
            peak = np.maximum.accumulate(cc)

            def first(mask):
                k = np.flatnonzero(mask)
                return k[0] if len(k) else None

            rules = {}
            rules["6개월 보유"] = r[125]
            rules["1년 보유"] = r[251]
            k = first(up >= 0.5)
            rules["+50% 목표 · 최대 1년"] = 0.5 if k is not None else r[251]
            k = first(up >= 1.0)
            rules["+100% 목표 · 최대 1년"] = 1.0 if k is not None else r[251]
            # 추적 손절: +30% 이상 간 뒤 고점 대비 -20% 밀리면 매도 (종가 기준, 다음 날 시가 대신 종가 근사)
            arm = np.maximum.accumulate(r) >= 0.3
            k = first(arm & (cc <= peak * 0.8))
            rules["+30% 후 고점 -20% 추적매도"] = r[k] if k is not None else r[251]
            # 20일선 이탈 매도: 6개월 이상 보유했거나 +30% 이상이면, 종가가 20일 평균 아래로 내려가면 매도
            ma20 = pd.Series(cc).rolling(20, min_periods=10).mean().to_numpy()
            k = first(((np.arange(len(cc)) >= 125) | (np.maximum.accumulate(r) >= 0.3)) & (cc < ma20))
            rules["+30% 또는 6개월 후 20일선 이탈 매도"] = r[k] if k is not None else r[251]
            out.append(dict(idx=idx, r63=r[62], r126=r[125], r252=r[251], max_up=np.nanmax(up), min_dn=np.nanmin(r),
                            spy252=spy_c.iat[gi + 252] / spy_o.iat[gi + 1] - 1, **{f"x:{k}": v for k, v in rules.items()}))
    p = pd.DataFrame(out).set_index("idx")
    return sig.join(p, how="inner")


def add_earnings(sig: pd.DataFrame) -> pd.DataFrame:
    ev = pd.read_pickle(OUT / "earn_events.pkl")
    ev["rday"] = ev["rday"].astype("datetime64[ns]")
    s = sig.assign(date=sig["date"].astype("datetime64[ns]")).sort_values("date")
    s = pd.merge_asof(s, ev[["ticker", "rday", "sue", "ear"]].sort_values("rday"), left_on="date", right_on="rday",
                      by="ticker", tolerance=pd.Timedelta(days=92))
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    drift = []
    for t, rd, d in zip(s.ticker, s.rday, s.date):
        if pd.isna(rd):
            drift.append(np.nan)
            continue
        c = data[t]["Close"]
        a, b = c.asof(rd), c.asof(d)
        drift.append(b / a - 1 if a and a > 0 else np.nan)
    s["pre_ear_drift"] = drift
    return s


def quintile_effect(df: pd.DataFrame, col: str, a: str, b: str, y: str) -> float:
    """기간 [a,b] 에서 날짜별 5분위 상위−하위의 y 평균 차이."""
    x = df[(df.date >= a) & (df.date <= b)].dropna(subset=[col, y])
    diffs = []
    for _, g in x.groupby("date"):
        if len(g) < 15 or g[col].nunique() < 5:
            continue
        q = g[col].rank(pct=True)
        diffs.append(g.loc[q > 0.8, y].mean() - g.loc[q <= 0.2, y].mean())
    return float(np.mean(diffs)) if len(diffs) >= 20 else np.nan


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cache = OUT / "winners.pkl"
    if cache.exists():
        df = pd.read_pickle(cache)
    else:
        sig = pd.read_pickle(OUT / "signals_plus.pkl")
        sig = add_earnings(sig.reset_index(drop=True))
        df = paths(sig.reset_index(drop=True))
        df.to_pickle(cache)
    df["big"] = (df.max_up >= 0.5).astype(float)
    df["huge"] = (df.max_up >= 1.0).astype(float)
    df["crash"] = (df.min_dn <= -0.5).astype(float)
    print(f"바닥권 신호 {len(df):,}건 (1년 경로 완료) · 1년 안에 +50% 도달 {df.big.mean():.0%} · +100% {df.huge.mean():.0%} · "
          f"-50% 이하 경험 {df.crash.mean():.0%}")

    print(f"\n[1단계] 요인별: 상위 20% − 하위 20% 의 '1년 안 +50% 도달 확률' 차이 (날짜별 평균)")
    print(f"{'요인':<20}{'학습 전반':>10}{'학습 후반':>10}{'채택':>6}{'검증(2016~)':>13}{'검증 1년수익차':>14}{'검증 -50%차':>12}")
    chosen = {}
    for col, label in FEATURES.items():
        h = [quintile_effect(df, col, a, b, "big") for a, b in TRAIN_HALVES]
        ok = all(np.isfinite(h)) and (all(v > 0.02 for v in h) or all(v < -0.02 for v in h))
        if ok:
            chosen[col] = 1 if h[0] > 0 else -1
        t = quintile_effect(df, col, *TEST, "big")
        tr = quintile_effect(df, col, *TEST, "r252")
        tc = quintile_effect(df, col, *TEST, "crash")
        print(f"{label:<20}{h[0]:>+10.1%}{h[1]:>+10.1%}{('O ' + ('+' if h[0] > 0 else '-')) if ok else '':>6}"
              f"{t:>+13.1%}{tr:>+14.1%}{tc:>+12.1%}")
    print("채택 요인:", {FEATURES[k]: ('클수록' if s > 0 else '작을수록') for k, s in chosen.items()})

    # 2단계: 채택 요인 순위 평균 점수 → 검증 구간 평가
    ranks = [df.groupby("date")[c].rank(pct=True) * s + (1 - s) / 2 * 1 for c, s in chosen.items()]
    ranks = [(df.groupby("date")[c].rank(pct=True) if s > 0 else 1 - df.groupby("date")[c].rank(pct=True)) for c, s in chosen.items()]
    df["bigscore"] = pd.concat(ranks, axis=1).mean(axis=1) if ranks else np.nan
    test = df[(df.date >= TEST[0]) & (df.date <= TEST[1])]
    print(f"\n[2단계] 검증 구간(2016~2025)에서 새 점수의 성과 (학습 구간 결과로만 만든 점수)")
    print(f"{'그룹':<26}{'건수':>7}{'+50% 도달':>10}{'+100% 도달':>11}{'-50% 경험':>10}{'1년 평균':>9}{'1년 중앙':>9}{'SPY':>7}")

    def row(label, x):
        print(f"{label:<26}{len(x):>7}{x.big.mean():>10.0%}{x.huge.mean():>11.0%}{x.crash.mean():>10.0%}"
              f"{x.r252.mean():>+9.1%}{x.r252.median():>+9.1%}{x.spy252.mean():>+7.1%}")
    row("바닥권 전체", test)
    for name, top in [("새 점수 상위 3종목/날짜", 3), ("새 점수 상위 10%", None)]:
        if top:
            x = test.sort_values("bigscore", ascending=False).groupby("date").head(top)
        else:
            x = test[test.groupby("date")["bigscore"].rank(pct=True) > 0.9]
        row(name, x)
    row("새 점수 하위 10%", test[test.groupby("date")["bigscore"].rank(pct=True) <= 0.1])
    row("기존 고래 점수 상위 3종목/날짜", test.sort_values("total", ascending=False).groupby("date").head(3))

    print(f"\n[3단계] 매도 규칙 비교 (검증 구간, 비용 {COST:.1%} 차감)")
    rules = [c for c in df.columns if c.startswith("x:")]
    print(f"{'매도 규칙':<34}" + "".join(f"{g:>22}" for g in ["바닥권 전체", "새 점수 상위 3", "고래 점수 상위 3"]))
    groups = [test, test.sort_values("bigscore", ascending=False).groupby("date").head(3),
              test.sort_values("total", ascending=False).groupby("date").head(3)]
    for rcol in rules:
        cells = []
        for x in groups:
            v = x[rcol] - COST
            cells.append(f"평균{v.mean():+.1%} 중앙{v.median():+.1%}")
        print(f"{rcol[2:]:<34}" + "".join(f"{c:>22}" for c in cells))
    print(f"같은 1년 SPY 평균 {test.spy252.mean():+.1%}")


if __name__ == "__main__":
    main()

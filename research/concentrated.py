"""집중 투자 검증: 바닥권 + 고래 매집 점수 상위 2~3종목에 나눠 담고, +100% 목표가에 팔거나 최대 보유 기간 후 판다.

  * 신호: research/long_signals.py 의 신호 테이블 (2005~, 바닥권 필터 통과 종목, 현재 점수 공식).
  * 진입: 신호일 다음 거래일 시가. 목표가: 장중 고가가 진입가 × (1 + target) 에 닿으면 그 가격에 매도.
  * 손절(선택): 종가가 진입가 × (1 - stop) 아래면 다음 날 시가 매도. 시세가 끊기면 마지막 종가로 청산.
  * 연속 운용: 자금을 N 등분해 각 칸이 비면 그다음 신호일의 상위 종목(보유 중인 종목 제외)을 산다.
    시작 월을 바꿔 가며 여러 번 돌려 '운에 따른 결과 분포'를 본다.

  python -m research.concentrated
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
MIN_RAW = 44.0
COST = 0.003


def trade(px: pd.DataFrame, cal: pd.DatetimeIndex, gi: int, target: float, stop: float | None, max_days: int):
    """신호 위치 gi 에서 진입한 거래 → (수익률, 청산 위치, 사유)."""
    o, h, c = px["Open"], px["High"], px["Close"]
    entry = o.iat[gi + 1]
    if not np.isfinite(entry) or entry <= 0:
        return None
    tp = entry * (1 + target)
    end = min(gi + max_days, len(cal) - 1)
    last = entry
    k = gi + 1
    while k <= end:
        if np.isfinite(c.iat[k]):
            if k > gi + 1 or True:
                if h.iat[k] >= tp:
                    return max(o.iat[k], tp) / entry - 1 if k > gi + 1 else tp / entry - 1, k, "목표"
            last = c.iat[k]
            if stop is not None and c.iat[k] <= entry * (1 - stop) and k + 1 <= end and np.isfinite(o.iat[k + 1]):
                return o.iat[k + 1] / entry - 1, k + 1, "손절"
        elif k > gi + 5 and not np.isfinite(c.iloc[k:end + 1]).any():
            return last / entry - 1, k, "상폐"
        k += 1
    return last / entry - 1, end, "기간 만료"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    cal = data["SPY"].index
    px = {t: df.reindex(cal) for t, df in data.items()}
    spy_c = data["SPY"]["Close"]
    sig = pd.read_pickle(OUT / "signals.pkl")
    sig = sig[sig.total >= MIN_RAW].sort_values(["date", "total"], ascending=[True, False])
    sig = sig[sig.date < "2025-12-01"]                          # 1년 보유가 끝난 신호만
    pos = {d: cal.get_loc(d) for d in sig.date.unique()}

    print("[거래 단위] 신호일마다 점수 상위 3종목 (2005~2025)")
    print(f"{'방식':<34}{'건수':>6}{'+100% 달성':>11}{'평균':>8}{'중앙값':>8}{'승률':>6}{'하위10%':>8}{'평균 보유':>9}  같은 기간 SPY")
    top3 = sig.groupby("date").head(3)
    rnd = sig.groupby("date").sample(n=1, random_state=0)
    for label, pool, target, stop, days in [
        ("상위3 · +100% 목표 · 최대 1년", top3, 1.0, None, 252),
        ("상위3 · +100% 목표 · 최대 2년", top3, 1.0, None, 504),
        ("상위3 · +100% 목표 · -30% 손절 · 1년", top3, 1.0, 0.30, 252),
        ("상위3 · +50% 목표 · 최대 1년", top3, 0.5, None, 252),
        ("무작위 바닥권 1종목 · +100% · 1년", rnd, 1.0, None, 252),
    ]:
        rows = []
        for r in pool.itertuples():
            gi = pos[r.date]
            res = trade(px[r.ticker], cal, gi, target, stop, days)
            if res is None:
                continue
            ret, k, why = res
            rows.append((ret - COST, why, k - gi, spy_c.iat[k] / data["SPY"]["Open"].iat[gi + 1] - 1))
        x = pd.DataFrame(rows, columns=["ret", "why", "days", "spy"])
        print(f"{label:<34}{len(x):>6}{(x.why == '목표').mean():>11.0%}{x.ret.mean():>+8.1%}{x.ret.median():>+8.1%}"
              f"{(x.ret > 0).mean():>6.0%}{x.ret.quantile(.1):>+8.1%}{x.days.mean():>8.0f}일  {x.spy.mean():+.1%}")

    print("\n[연속 운용] 자금을 3칸으로 나눠 칸이 비면 다음 신호일 상위 종목 매수, +100% 목표 · 최대 1년")
    print("  시작 시점을 5개월 간격으로 바꿔 20번 운용한 결과 (각 5년)")
    dates = sorted(pos)
    by_date = {d: list(g.ticker) for d, g in sig.groupby("date")}
    results = []
    for s in range(0, len(dates), 10):
        start = dates[s]
        stop_i = cal.searchsorted(start + pd.DateOffset(years=5))
        if stop_i >= len(cal):
            break
        slots = [None] * 3          # (ticker, entry_gi, value_at_entry)
        cash = [1 / 3] * 3
        held_until = [0] * 3
        for d in dates[s:]:
            gi = pos[d]
            if gi >= stop_i:
                break
            for j in range(3):
                if slots[j] is not None and gi >= held_until[j]:
                    t, egi, val = slots[j]
                    cash[j] = val
                    slots[j] = None
                if slots[j] is None:
                    holding = {sl[0] for sl in slots if sl}
                    cand = [t for t in by_date[d] if t not in holding]
                    if not cand:
                        continue
                    t = cand[0]
                    res = trade(px[t], cal, gi, 1.0, None, 252)
                    if res is None:
                        continue
                    ret, k, _ = res
                    slots[j] = (t, gi, cash[j] * (1 + ret - COST))
                    held_until[j] = k
        # 남은 포지션은 기간 끝 시가로 평가
        final = 0.0
        for j in range(3):
            if slots[j] is None:
                final += cash[j]
            else:
                t, egi, _ = slots[j]
                c = px[t]["Close"].iloc[egi + 1:stop_i + 1].dropna()
                final += cash[j] * (c.iat[-1] / px[t]["Open"].iat[egi + 1] if len(c) else 1)
        spy5 = spy_c.iat[stop_i] / spy_c.asof(start)
        results.append((start, final, spy5))
    r = pd.DataFrame(results, columns=["start", "strat", "spy"])
    r["cagr"], r["spy_cagr"] = r.strat ** 0.2 - 1, r.spy ** 0.2 - 1
    for row in r.itertuples():
        print(f"  {row.start:%Y-%m} 시작: 5년 뒤 {row.strat:.2f}배 (연 {row.cagr:+.1%}) · SPY {row.spy:.2f}배 (연 {row.spy_cagr:+.1%})"
              f"{'  ← SPY 초과' if row.strat > row.spy else ''}")
    print(f"  SPY를 이긴 횟수 {(r.strat > r.spy).sum()}/{len(r)} · 연수익 중앙값 {r.cagr.median():+.1%} (SPY {r.spy_cagr.median():+.1%}) · "
          f"최악 {r.cagr.min():+.1%} · 최고 {r.cagr.max():+.1%}")


if __name__ == "__main__":
    main()

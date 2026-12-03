"""마틴게일식 운용 검증 (바닥권 '크게 움직일 종목' 상위 10%, 2005~2025).

  A. 물타기: 1단위 매수 → -25% 에서 2단위 → -50% 에서 4단위 추가. 평균 단가 +50% 에서 전량 매도, 아니면 1년 뒤.
     비교: 1단위만 사서 +50% 매도 / 1년 (기본).
  B. 베팅 키우기: 거래를 순서대로 하며 잃으면 다음 거래 금액을 2배, 이기면 처음 금액으로.
     자금 100 으로 시작, 처음 금액 5. 실제 거래 수익률 분포에서 무작위로 뽑아 1만 번 반복.

  python -m research.martingale
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from whale.bottom import FACTORS

OUT = Path(__file__).resolve().parent.parent / "data" / "long"
COST = 0.003


def averaging_down(o, h, c, levels=((0.25, 2), (0.5, 4)), target=0.5, days=252):
    """반환: (투입 단위 합, 회수 금액, 최대 투입 단위). 단가 1 기준."""
    e = o[0]
    units, cost = 1.0, 1.0            # 보유 수량(주 단위가 아닌 '진입가 기준 금액'), 투입 금액
    shares = 1.0 / e
    added = set()
    for k in range(min(days, len(c))):
        if not np.isfinite(c[k]):
            continue
        for j, (drop, mult) in enumerate(levels):
            if j not in added and c[k] <= e * (1 - drop):
                shares += mult / c[k]
                cost += mult
                added.add(j)
        avg = cost / shares
        if np.isfinite(h[k]) and h[k] >= avg * (1 + target):
            return cost, shares * avg * (1 + target), cost
    last = c[np.isfinite(c[:days])]
    return cost, shares * (last[-1] if len(last) else e), cost


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    df = pd.read_pickle(OUT / "reversal.pkl")
    df = df[df.date <= "2025-11-30"].copy()
    g = df.groupby("date")
    df["ms"] = pd.concat([g[c].rank(pct=True) if s > 0 else 1 - g[c].rank(pct=True) for c, s in FACTORS.items()],
                         axis=1).mean(axis=1)
    df = df[df.groupby("date")["ms"].rank(pct=True) > 0.9]
    with (OUT / "prices.pkl").open("rb") as fh:
        data = pickle.load(fh)
    cal = data["SPY"].index
    base, mart = [], []
    for t, x in df.groupby("ticker"):
        px = data[t].reindex(cal)
        o, h, c = px["Open"].to_numpy(), px["High"].to_numpy(), px["Close"].to_numpy()
        for d, st in zip(x.date, x.state):
            gi = cal.get_loc(d)
            if gi + 253 >= len(cal) or not np.isfinite(o[gi + 1]):
                continue
            seg = slice(gi + 1, gi + 253)
            oo, hh, cc = o[seg], h[seg], c[seg]
            # 시세 끊김(상폐) → 마지막 종가 고정
            fin = np.flatnonzero(np.isfinite(cc))
            if len(fin) and fin[-1] < len(cc) - 1:
                cc = cc.copy(); hh = hh.copy()
                cc[fin[-1] + 1:] = cc[fin[-1]]; hh[fin[-1] + 1:] = cc[fin[-1]]
            inv, back, _ = averaging_down(oo, hh, cc, levels=())
            base.append((st, back / inv - 1 - COST, inv))
            inv, back, _ = averaging_down(oo, hh, cc)
            mart.append((st, back / inv - 1 - COST, inv, back - inv))
    b = pd.DataFrame(base, columns=["state", "ret", "inv"])
    m = pd.DataFrame(mart, columns=["state", "ret", "inv", "pnl"])

    print("[A] 물타기 (-25% 에서 2배, -50% 에서 4배 추가) vs 1번만 매수 · 둘 다 평균단가 +50% 매도 또는 1년")
    print(f"{'':<26}{'건수':>7}{'평균 수익률':>11}{'중앙값':>8}{'손실 비율':>9}{'-30% 이하':>10}{'평균 투입':>9}{'최대 투입':>9}{'평균 손익(1단위 기준)':>20}")
    for st in [None, "상승 지속", "하락 추세", "상승 전환 직후"]:
        bb = b if st is None else b[b.state == st]
        mm = m if st is None else m[m.state == st]
        lab = st or "전체"
        print(f"{lab + ' · 1번만':<26}{len(bb):>7}{bb.ret.mean():>+11.1%}{bb.ret.median():>+8.1%}{(bb.ret < 0).mean():>9.0%}"
              f"{(bb.ret <= -.3).mean():>10.0%}{1:>9.1f}{1:>9.1f}{bb.ret.mean():>+20.2f}")
        print(f"{lab + ' · 물타기':<26}{len(mm):>7}{mm.ret.mean():>+11.1%}{mm.ret.median():>+8.1%}{(mm.ret < 0).mean():>9.0%}"
              f"{(mm.ret <= -.3).mean():>10.0%}{mm.inv.mean():>9.1f}{mm.inv.max():>9.1f}{mm.pnl.mean():>+20.2f}")
    big = m[m.inv >= 7]
    print(f"  7단위까지 다 들어간 거래 {len(big)}건({len(big) / len(m):.0%}): 평균 수익률 {big.ret.mean():+.1%} · "
          f"손실 비율 {(big.ret < 0).mean():.0%} · 평균 손익 {big.pnl.mean():+.2f}단위 · 최악 {big.pnl.min():+.2f}단위")

    print("\n[B] 베팅 키우기: 잃으면 다음 거래 2배 (자금 100, 처음 5), 실제 거래 수익률에서 무작위 추출 1만 번")
    rng = np.random.default_rng(0)
    for st in [None, "상승 지속"]:
        rets = (b if st is None else b[b.state == st]).ret.to_numpy()
        for n_trades in (20, 50):
            final_mg, final_flat, ruined = [], [], 0
            for _ in range(10000):
                r = rng.choice(rets, n_trades)
                cap, bet, flat = 100.0, 5.0, 100.0
                for x in r:
                    stake = min(bet, cap)
                    if stake <= 0.5:
                        break
                    cap += stake * x
                    bet = 5.0 if x > 0 else bet * 2
                    flat += 5.0 * x
                ruined += cap < 20
                final_mg.append(cap)
                final_flat.append(flat)
            fm, ff = np.array(final_mg), np.array(final_flat)
            print(f"  {(st or '전체') + f' · {n_trades}번 거래':<22} 마틴게일: 중앙 {np.median(fm):6.1f} · 평균 {fm.mean():6.1f} · "
                  f"하위10% {np.quantile(fm, .1):6.1f} · 자금 80% 이상 잃음 {ruined / 10000:.1%}  |  "
                  f"매번 5씩: 중앙 {np.median(ff):6.1f} · 하위10% {np.quantile(ff, .1):6.1f}")


if __name__ == "__main__":
    main()

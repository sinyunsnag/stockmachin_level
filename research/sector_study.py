"""검증 2: 업종(섹터)의 미래 상대수익을 예측할 수 있는가.

데이터: Ken French 49개 업종 월간 수익률 (1926~), 10개 업종으로 재확인.
각 월말 시점에 업종별 신호를 계산하고, 이후 6/12개월 '업종 평균 대비' 수익률과의 관계를 본다.
  * 순위상관(IC): 매월 업종 순위끼리 상관 → 평균. 0.05 이상이면 실전적으로 의미 있는 수준.
  * 상위 1/5 업종 - 하위 1/5 업종 수익률 차이
  * 전반부/후반부 일관성
또한 경기 국면(실업률 상승 등)에 따라 어떤 업종이 강했는지 본다.

실행: .venv/Scripts/python.exe research/sector_study.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
import pandas as pd

from whale.longdata import FRENCH10_KO, fred, french


def signals(r: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """r: 월간 수익률 (행=월, 열=업종). 모든 신호는 t 시점까지의 정보만 사용."""
    lr = np.log1p(r)
    s = {
        "1개월 수익률(단기반전)": lr,
        "모멘텀 12-1개월": lr.rolling(11).sum().shift(1),
        "6개월 수익률": lr.rolling(6).sum(),
        "장기반전 36개월(t-36~t-12)": lr.rolling(24).sum().shift(12),
        "60개월 수익률(과열)": lr.rolling(60).sum(),
        "과열도: 12개월수익 z-score": (lr.rolling(12).sum() - lr.rolling(12).sum().rolling(120, min_periods=60).mean())
                                  / lr.rolling(12).sum().rolling(120, min_periods=60).std(),
        "변동성 12개월": r.rolling(12).std(),
    }
    return s


def forward_excess(r: pd.DataFrame, h: int) -> pd.DataFrame:
    cum = np.log1p(r).rolling(h).sum().shift(-h)          # t+1 ~ t+h
    return cum.sub(cum.mean(axis=1), axis=0)              # 업종 평균 대비


def evaluate(sig: pd.DataFrame, fwd: pd.DataFrame, min_n: int = 8) -> dict:
    sr, fr = sig.rank(axis=1), fwd.rank(axis=1)
    ok = sig.notna() & fwd.notna()
    ics, spreads, dates = [], [], []
    for t in sig.index:
        m = ok.loc[t]
        if m.sum() < min_n:
            continue
        a, b = sr.loc[t, m], fr.loc[t, m]
        ics.append(np.corrcoef(a, b)[0, 1])
        k = max(int(m.sum() / 5), 1)
        top, bot = sig.loc[t, m].nlargest(k).index, sig.loc[t, m].nsmallest(k).index
        spreads.append(fwd.loc[t, top].mean() - fwd.loc[t, bot].mean())
        dates.append(t)
    ic = pd.Series(ics, index=dates)
    sp = pd.Series(spreads, index=dates)
    mid = ic.index[len(ic) // 2]
    return {"기간": f"{dates[0].year}~{dates[-1].year}", "IC": ic.mean(), "IC>0 비율": (ic > 0).mean(),
            "전반 IC": ic[ic.index < mid].mean(), "후반 IC": ic[ic.index >= mid].mean(),
            "최근20년 IC": ic[ic.index >= ic.index[-1] - pd.DateOffset(years=20)].mean(),
            "상위-하위": sp.mean()}


def regime_table(r10: pd.DataFrame, h: int = 6) -> pd.DataFrame:
    """경기 국면별 이후 h개월 업종 초과수익 (발표 지연 1개월 반영)."""
    un = fred("UNRATE")
    ip = fred("INDPRO")
    cpi = fred("CPIAUCSL")
    curve = fred("T10Y3M")
    idx = r10.index
    lag = lambda s: s.reindex(idx).shift(1)
    states = {
        "실업률 상승 시작(경기 꺾임)": lag(un - un.rolling(12).min()) >= 0.5,
        "실업률 최저권(호황 정점)": lag(un.rank(pct=True) if False else (un - un.rolling(120).min()) / (un.rolling(120).max() - un.rolling(120).min())) <= 0.15,
        "실업률 최고권(불황 바닥)": lag((un - un.rolling(120).min()) / (un.rolling(120).max() - un.rolling(120).min())) >= 0.85,
        "산업생산 감소": lag(ip / ip.shift(12) - 1) < 0,
        "물가 4% 이상": lag(cpi / cpi.shift(12) - 1) >= 0.04,
        "장단기 금리 역전": lag(curve) < 0,
    }
    fwd = forward_excess(r10, h)
    rows = {}
    for name, st in states.items():
        st = st.fillna(False)
        if st.sum() < 24:
            continue
        sub = fwd[st]
        mid = sub.index[len(sub) // 2]
        avg = sub.mean()
        first, second = sub[sub.index < mid].mean(), sub[sub.index >= mid].mean()
        rows[name] = {c: f"{avg[c]:+.1%}{'' if np.sign(first[c]) == np.sign(second[c]) else '?'}" for c in r10.columns}
        rows[name]["(개월수)"] = int(st.sum())
    t = pd.DataFrame(rows).T
    t.columns = [FRENCH10_KO.get(c, (c,))[0] for c in t.columns]
    return t


if __name__ == "__main__":
    r49 = french("49_Industry_Portfolios")
    r10 = french("10_Industry_Portfolios")
    for h in (6, 12):
        rows = []
        for name, sig in signals(r49).items():
            rows.append({"신호": name, **evaluate(sig, forward_excess(r49, h))})
        t = pd.DataFrame(rows).set_index("신호")
        for c in t.columns:
            if c in ("IC", "전반 IC", "후반 IC", "최근20년 IC"):
                t[c] = t[c].map(lambda v: f"{v:+.3f}")
            elif c == "IC>0 비율":
                t[c] = t[c].map(lambda v: f"{v:.0%}")
            elif c == "상위-하위":
                t[c] = t[c].map(lambda v: f"{v:+.1%}")
        print(f"\n=== 49개 업종: 신호 → 이후 {h}개월 업종평균 대비 수익 ===")
        print(t.to_string())

    print("\n=== 10개 업종 재확인 (12개월) ===")
    rows = [{"신호": n, **evaluate(s, forward_excess(r10, 12), min_n=8)} for n, s in signals(r10).items()]
    print(pd.DataFrame(rows).set_index("신호")[["IC", "전반 IC", "후반 IC", "최근20년 IC", "상위-하위"]].round(3).to_string())

    print("\n=== 경기 국면별 이후 6개월 업종 초과수익 (?: 전반/후반 방향 불일치) ===")
    print(regime_table(r10).to_string())

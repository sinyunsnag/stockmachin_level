"""검증 1: '호황일 때 오히려 떨어진다'는 가설.

각 지표를 5분위(Q1 낮음 ~ Q5 높음)로 나눠 이후 12개월 미국 주식시장 수익률(배당 포함)을 비교한다.
경제지표는 발표 지연을 고려해 1개월 늦춰 사용한다 (미래 정보 누설 방지).
전반부/후반부로 나눠 두 기간 모두에서 같은 방향인지 확인한다.

실행: .venv/Scripts/python.exe research/market_study.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
import pandas as pd

from whale.longdata import fred, french, shiller

H = 12  # 예측 기간 (개월)


def build() -> pd.DataFrame:
    ff = french("F-F_Research_Data_Factors")
    mret = ff["Mkt-RF"] + ff["RF"]                       # 시장 총수익률 (월)
    idx = (1 + mret).cumprod()
    d = pd.DataFrame(index=mret.index)
    d["fwd12"] = idx.shift(-H) / idx - 1                 # 이후 12개월 수익률
    d["fwd12_ex"] = (idx.shift(-H) / idx) / (1 + ff["RF"]).cumprod().pipe(lambda r: r.shift(-H) / r) - 1

    # 가격 기반 '호황' 지표
    d["과거12개월수익률"] = idx / idx.shift(12) - 1
    d["과거36개월수익률"] = idx / idx.shift(36) - 1
    d["10개월이평 괴리"] = idx / idx.rolling(10).mean() - 1

    # 밸류에이션
    sh = shiller()
    d["CAPE"] = sh["cape"].reindex(d.index)
    real = (sh["price"] / sh["cpi"]).reindex(d.index)
    d["실질가격/10년평균"] = real / real.rolling(120).mean()

    # 경제지표 (발표 지연 1개월)
    lag = lambda s: s.reindex(d.index).shift(1)
    d["소비자심리"] = lag(fred("UMCSENT"))
    un = fred("UNRATE")
    d["실업률"] = lag(un)
    d["실업률-12개월최저"] = lag(un - un.rolling(12).min())     # 실업률 상승 시작 (경기 꺾임)
    d["장단기금리차"] = lag(fred("T10Y3M"))
    d["신용스프레드"] = lag(fred("BAA10Y"))
    d["VIX"] = lag(fred("VIXCLS"))
    d["금융여건(NFCI)"] = lag(fred("NFCI"))
    ip = fred("INDPRO")
    d["산업생산 12개월 증가율"] = lag(ip / ip.shift(12) - 1)
    cpi = fred("CPIAUCSL")
    d["물가상승률"] = lag(cpi / cpi.shift(12) - 1)

    # 종합 '호황 지수' = 심리↑ 실업률↓ 과거수익↑ VIX↓ 스프레드↓ 의 z-score 평균 (확장 창 → 미래 누설 없음)
    def z(s):
        return (s - s.expanding(60).mean()) / s.expanding(60).std()
    d["호황지수(종합)"] = pd.concat([z(d["소비자심리"]), -z(d["실업률"]), z(d["과거12개월수익률"]),
                                -z(d["신용스프레드"])], axis=1).mean(axis=1, skipna=False)
    return d


def quintiles(d: pd.DataFrame, col: str) -> dict:
    x = d[[col, "fwd12"]].dropna()
    if len(x) < 120:
        return {}
    mid = x.index[len(x) // 2]
    out = {"기간": f"{x.index[0].year}~{x.index[-1].year}", "n(월)": len(x)}
    q = pd.qcut(x[col].rank(method="first"), 5, labels=False)
    g = x.groupby(q)["fwd12"]
    for k, v in g.mean().items():
        out[f"Q{k + 1}"] = v
    out["Q5-Q1"] = g.mean().iloc[-1] - g.mean().iloc[0]
    out["Q5 하락확률"] = float((x.loc[q == 4, "fwd12"] < 0).mean())
    out["Q1 하락확률"] = float((x.loc[q == 0, "fwd12"] < 0).mean())
    # 전반부/후반부 각각 같은 방향인가 (분위 경계는 각 구간 안에서 다시 계산)
    signs = []
    for part in (x[x.index < mid], x[x.index >= mid]):
        qq = pd.qcut(part[col].rank(method="first"), 5, labels=False)
        gm = part.groupby(qq)["fwd12"].mean()
        signs.append(gm.iloc[-1] - gm.iloc[0])
    out["전반 Q5-Q1"], out["후반 Q5-Q1"] = signs
    out["일관성"] = "O" if np.sign(signs[0]) == np.sign(signs[1]) else "X"
    return out


if __name__ == "__main__":
    d = build()
    rows = []
    for col in [c for c in d.columns if not c.startswith("fwd")]:
        r = quintiles(d, col)
        if r:
            rows.append({"지표": col, **r})
    t = pd.DataFrame(rows).set_index("지표")
    fmt = t.copy()
    for c in [c for c in t.columns if c.startswith("Q") or "Q5-Q1" in c]:
        fmt[c] = t[c].map(lambda v: f"{v:+.1%}")
    print(f"지표 5분위별 이후 {H}개월 미국 주식시장 수익률 (Q1=지표 최저, Q5=최고)\n")
    print(fmt.to_string())
    d.to_pickle(Path(__file__).resolve().parent / "market_features.pkl")

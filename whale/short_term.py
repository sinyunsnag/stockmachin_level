"""단기(1~3개월) 상승 후보: 바닥권과 무관하게 '지금 무언가 움직이는' 종목을 숫자로 추리고, 판단은 Claude 가 한다.

추리기 기준 (판단할 후보를 고르는 용도. 20년 검증에서 단독 효과는 약하거나 엇갈림 → 수익 예측 근거로 쓰지 않음)
  * 잔차 모멘텀: 시장과 무관하게 꾸준히 오른 정도 (whale.momentum, 최근 1개월 제외 11개월)
  * 최근 10거래일 안의 거래량 동반 급등 (SPY 대비 +8%·거래량 3배 — 뉴스 흔적)
  * 최근 90일 증권사 목표가 상향 − 하향
유동성: 주가 $5 이상, 50일 평균 거래대금 $20M 이상.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import bottom
from .gics_ko import industry_ko, sector_ko
from .momentum import scores as resid_scores

MIN_PRICE, MIN_DV = 5.0, 20e6
POOL_MOM, TOP = 30, 12


def candidates(data: dict[str, pd.DataFrame], targets: list[str], bench: pd.Series, meta: pd.DataFrame,
               top: int = TOP) -> list[dict]:
    market = np.log(bench).diff()
    rows = []
    for t in targets:
        df = data[t]
        c = df["Close"]
        if len(c) < 260 or (bench.index[-1] - c.index[-1]).days > 7:
            continue
        dv = (c * df["Volume"]).iloc[-50:].mean()
        if c.iat[-1] < MIN_PRICE or dv < MIN_DV:
            continue
        resid, _ = resid_scores(c, market.reindex(c.index))
        rows.append(dict(ticker=t, price=float(c.iat[-1]), resid=float(resid.iat[-1]) if np.isfinite(resid.iat[-1]) else np.nan,
                         ret5=float(c.iat[-1] / c.iat[-6] - 1), ret21=float(c.iat[-1] / c.iat[-22] - 1),
                         hi52=float(c.iat[-1] / c.iloc[-252:].max() - 1), jump=bottom.news_jump(df, bench, days=10)))
    if not rows:
        return []
    df = pd.DataFrame(rows)
    df["resid_rank"] = df.resid.rank(ascending=False)
    pool = df[(df.resid_rank <= POOL_MOM) | df.jump.notna()].copy()
    with ThreadPoolExecutor(3) as ex:
        pool["analyst"] = list(ex.map(bottom.analyst_flow, pool.ticker))
    net = pool.analyst.map(lambda a: (a["pt_up"] - a["pt_down"]) if a else 0)
    pool["pre"] = (pool.resid.rank(pct=True).fillna(0) + net.rank(pct=True) + pool.jump.notna().astype(float)) / 3
    pool = pool.sort_values("pre", ascending=False).head(top)
    out = []
    for r in pool.to_dict("records"):
        info = meta.loc[r["ticker"]] if r["ticker"] in meta.index else None
        sec = info["sector"] if info is not None else None
        ind = info["industry"] if info is not None else None
        out.append({**r, "name": (info["name"] if info is not None else None) or r["ticker"],
                    "sector_ko": sector_ko(sec), "industry_ko": industry_ko(ind),
                    "resid_rank": int(r["resid_rank"]) if np.isfinite(r["resid_rank"]) else None,
                    "universe_n": len(df)})
    return out

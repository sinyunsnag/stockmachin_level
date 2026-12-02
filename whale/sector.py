"""섹터 상대강도와 시장 참여도.

RS = 동일가중 섹터 ETF / SPY.  RS 수준 = RS / RS 63일 평균 - 1,  RS 모멘텀 = RS 수준의 10일 변화.
수준 > 0 이고 모멘텀 > 0 이면 '주도'.

백테스트(2024-10~2026-09)에서 섹터 국면 자체는 종목 수익을 일관되게 예측하지 못했다.
두 계산법(구성종목 동일가중 / 섹터 ETF) 모두에서 일관된 결과는 하나뿐:
주도 섹터인데 혼자 크게 빠진 종목은 60일 하위10% 손실이 약 -30%로 가장 컸다 (다른 국면 -21~-23%).
→ 섹터 강세와 무관한 회사 고유 악재일 가능성이 높으므로 경고로 표시한다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .gics_ko import sector_ko

EQUAL_WEIGHT = "RSP"
SECTOR_ETF = {
    "Information Technology": "RSPT", "Financials": "RSPF", "Health Care": "RSPH",
    "Consumer Discretionary": "RSPD", "Consumer Staples": "RSPS", "Energy": "RSPG",
    "Industrials": "RSPN", "Materials": "RSPM", "Utilities": "RSPU",
    "Real Estate": "RSPR", "Communication Services": "RSPC",
}


def _relative_return(data: dict[str, pd.DataFrame], ticker: str, spy: pd.Series, days: int) -> float | None:
    if ticker not in data or len(spy) <= days:
        return None
    dates = spy.index[[-days - 1, -1]]
    closes = data[ticker]["Close"].reindex(dates).to_numpy()
    if not np.isfinite(closes).all() or (closes <= 0).any():
        return None
    ratio = closes / spy.reindex(dates).to_numpy()
    return float(ratio[1] / ratio[0] - 1)


def market_breadth(data: dict[str, pd.DataFrame]) -> dict:
    """같은 미국 거래일에 시세가 있는 ETF로 시장 참여도를 요약한다."""
    spy = data["SPY"]["Close"]
    spy = spy[np.isfinite(spy) & (spy > 0)]
    sector_returns = [_relative_return(data, etf, spy, 63) for etf in SECTOR_ETF.values()]
    observed = [ret for ret in sector_returns if ret is not None]
    return dict(
        spy_200_gap=float(spy.iloc[-1] / spy.iloc[-200:].mean() - 1) if len(spy) >= 200 else None,
        spy_63=float(spy.iloc[-1] / spy.iloc[-64] - 1) if len(spy) > 63 else None,
        rsp_20=_relative_return(data, EQUAL_WEIGHT, spy, 20),
        rsp_63=_relative_return(data, EQUAL_WEIGHT, spy, 63),
        sectors_ahead=sum(ret > 0 for ret in observed),
        sectors_observed=len(observed),
        sectors_total=len(SECTOR_ETF),
    )


def leading_sectors(data: dict[str, pd.DataFrame]) -> dict[str, dict]:
    """{GICS 섹터: {leading: bool, r3m: float}} — data 에 SECTOR_ETF 와 SPY 시세 필요."""
    spy = data["SPY"]["Close"]
    out = {}
    for sec, etf in SECTOR_ETF.items():
        if etf not in data:
            continue
        idx = data[etf]["Close"].dropna()
        if len(idx) < 80:
            continue
        rs = idx / spy.reindex(idx.index).ffill()
        lvl = rs / rs.rolling(63).mean() - 1
        mom = lvl - lvl.shift(10)
        out[sec] = dict(leading=bool(lvl.iloc[-1] > 0 and mom.iloc[-1] > 0),
                        r3m=float(idx.iloc[-1] / idx.iloc[-64] - 1), sector_ko=sector_ko(sec))
    return out


def lone_faller_warning(sector: str | None, drawdown: float, sectors: dict) -> str | None:
    s = sectors.get(sector or "")
    if s and s["leading"] and np.isfinite(drawdown) and drawdown >= 0.35:
        return (f"섹터({s['sector_ko']})는 시장 대비 강세인데 이 종목만 고점 대비 {-drawdown:.0%} — "
                "회사 고유 악재 가능성. 백테스트상 큰 손실 위험이 가장 큰 유형이므로 실적·공시 확인 필요")
    return None

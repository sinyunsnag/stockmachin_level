"""시장 참여도 (SPY 200일선 격차, 동일가중 RSP/SPY, 63일간 SPY 를 앞선 섹터 수) — 리포트 2장 참고 정보.

예전의 "주도 섹터 안 단독 급락" 경고는 2년 자료에서만 통했고 20년 검증(research/rebound.py, 혼자 빠진 정도)에서
효과가 없어 제거했다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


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


"""잔차 모멘텀 점수와 월간 종목 교체 계획."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .data import BENCH, download
from .universe import _cached

TOP, KEEP = 10, 20
MARKET_TZ = "America/New_York"


def scores(close: pd.Series, market: pd.Series) -> tuple[pd.Series, pd.Series]:
    returns = np.log(close.where(close > 0)).diff()
    paired_market = market.where(returns.notna())
    beta = returns.rolling(252, min_periods=200).cov(paired_market) / paired_market.rolling(252, min_periods=200).var()
    residual = (returns - beta.shift(1) * market).shift(21)
    window = residual.rolling(231, min_periods=200)
    sigma = window.std()
    adjusted = window.mean() / sigma.where(sigma > 0)
    ordinary = close.shift(21) / close.shift(252) - 1
    ready = close.gt(0) & np.isfinite(ordinary) & np.isfinite(adjusted)
    return adjusted.where(ready), ordinary.where(ready)


def select_ranked(ranked, held: set, *, top: int = TOP, keep: int = KEEP) -> list:
    """보유 종목을 유지 순위 안에서 우선 배정하고, 높은 순위부터 빈자리를 채운다."""
    retained = [ticker for ticker in ranked[:keep] if ticker in held][:top]
    retained_set = set(retained)
    return (retained + [ticker for ticker in ranked if ticker not in retained_set])[:top]


def monthly_plan(data: dict[str, pd.DataFrame], membership: pd.DataFrame, held: set[str], today: date) -> dict:
    """미국 날짜로 끝난 달의 마지막 SPY 종가에서 순위와 보유 후보를 확정한다."""
    benchmark = data.get(BENCH)
    if benchmark is None or benchmark.empty:
        raise ValueError("SPY 시세를 확인할 수 없습니다.")
    close = benchmark["Close"].dropna()
    current_month = pd.Period(today, freq="M")
    last_month = close[close.index.to_period("M") == current_month - 1]
    if last_month.empty:
        raise ValueError("지난달 SPY 종가를 확인할 수 없습니다.")
    signal = last_month.index[-1]
    entries = close.index[(close.index > signal) & (close.index <= pd.Timestamp(today))]
    members = set(membership.loc[(membership["start"] <= signal) & (signal < membership["end"]), "ticker"])
    if not members:
        raise ValueError("지난달 S&P 500 구성 종목을 확인할 수 없습니다.")

    history = close.loc[:signal]
    market = np.log(history).diff()
    factors = {}
    for ticker in sorted(members & data.keys() - {BENCH}):
        prices = data[ticker]["Close"].reindex(history.index)
        residual, _ = scores(prices, market)
        value = residual.iat[-1]
        if np.isfinite(value):
            factors[ticker] = float(value)
    if not factors:
        raise ValueError("점수를 계산할 종목 시세 이력이 부족합니다.")

    ranked = sorted(factors, key=lambda ticker: (-factors[ticker], ticker))
    ranks = {ticker: i for i, ticker in enumerate(ranked, 1)}
    pending = sorted((held & members) - factors.keys())
    selected = select_ranked(ranked, held, top=max(0, TOP - len(pending)))
    selected_set = set(selected)
    return dict(
        as_of=signal.date(), first_session=entries[0].date() if len(entries) else None,
        members=len(members), ranked=len(ranked), pending=pending,
        positions=[dict(ticker=t, rank=ranks[t], score=factors[t], held=t in held)
                   for t in sorted(selected, key=ranks.get)],
        exits=[dict(ticker=t, rank=ranks.get(t)) for t in sorted(held - selected_set - set(pending))],
    )


def _month_snapshot(path: Path, month_start: pd.Timestamp, use_cache: bool):
    if not use_cache or not path.is_file():
        return None
    saved = pd.Timestamp(path.stat().st_mtime, unit="s", tz=MARKET_TZ)
    if saved.tz_localize(None) < month_start:
        return None
    return pd.read_pickle(path)


def latest_plan(held: set[str], *, use_cache: bool = True) -> dict:
    from research.long_data import OUT, membership as index_membership

    today = pd.Timestamp.now(tz=MARKET_TZ).date()
    month_start = pd.Timestamp(today.replace(day=1))
    previous_start = month_start - pd.offsets.MonthBegin(1)
    membership = _month_snapshot(OUT / "membership.pkl", month_start, use_cache)
    if membership is None:
        membership = (_cached("sp500_membership", lambda: index_membership("sp500"))
                      if use_cache else index_membership("sp500"))
    membership = membership.loc[membership["index"] == "sp500"]
    relevant = membership.loc[(membership["start"] < month_start) & (membership["end"] > previous_start)]

    data = _month_snapshot(OUT / "prices.pkl", month_start, use_cache)
    benchmark = data.get(BENCH) if data is not None else None
    if benchmark is None or not (benchmark.index >= month_start).any():
        data = download(sorted(set(relevant["ticker"])), period="3y", use_cache=use_cache)
    return monthly_plan(data, relevant, held, today)

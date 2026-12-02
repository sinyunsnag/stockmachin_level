"""같은 바닥 유형과 점수 등급의 과거 20·60거래일 수익률."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import StrategyConfig
from .strategy import MIN_BARS, grade, score_at

HOLDS = (20, 60)
# ponytail: 표본 기간이 겹친다. 신뢰구간이 필요하면 신호일 단위 블록으로 재표본한다.
SIGNAL_STEP = 10
MIN_SAMPLES = 30
MIN_SIGNAL_DATES = 5


def signal_windows(benchmark: pd.DataFrame, holds=HOLDS, step: int = SIGNAL_STEP, start: int = MIN_BARS) -> dict:
    """SPY 거래일 기준 신호일, 다음 시가 진입일, 보유 종료일을 정한다."""
    holds = sorted(set(holds))
    if not holds or holds[0] < 1 or step < 1:
        raise ValueError("보유 기간과 신호 간격은 1거래일 이상이어야 합니다.")
    dates = benchmark.index
    windows = {}
    for i in range(start, len(dates) - holds[0], step):
        entry = benchmark["Open"].iat[i + 1]
        if not np.isfinite(entry) or entry <= 0:
            continue
        exits = []
        for hold in holds:
            if i + hold >= len(dates):
                break
            close = benchmark["Close"].iat[i + hold]
            if np.isfinite(close) and close > 0:
                exits.append((hold, dates[i + hold], close / entry - 1))
        if exits:
            windows[dates[i]] = (dates[i + 1], exits)
    return windows


def forward_returns(prices: pd.DataFrame, entry_day: pd.Timestamp, exits: list):
    """시장과 같은 거래일에 시가 진입·종가 종료한 수익률. 시세가 빠진 경우 NaN."""
    entry = prices["Open"].get(entry_day, np.nan)
    for hold, exit_day, spy_return in exits:
        close = prices["Close"].get(exit_day, np.nan)
        ret = close / entry - 1 if np.isfinite(entry) and entry > 0 and np.isfinite(close) and close > 0 else np.nan
        yield hold, ret, spy_return


def historical_samples(prices: pd.DataFrame, features: pd.DataFrame, windows: dict, cfg: StrategyConfig):
    """신호일에 필터를 통과한 종목의 관측 수익률을 같은 기간의 SPY와 비교한다."""
    for i, (day, (entry_day, exits)) in zip(features.index.get_indexer(list(windows)), windows.items()):
        if i < MIN_BARS or entry_day not in prices.index:
            continue
        signal = score_at(features, i, cfg)
        if not signal.passed:
            continue
        for hold, ret, spy_return in forward_returns(prices, entry_day, exits):
            if np.isfinite(ret):
                yield (signal.metrics["setup"], grade(signal.score100), hold), (day, ret, ret > spy_return)


def summarize_samples(samples: dict) -> dict:
    groups = dict(samples)
    for (setup, _, hold), observations in samples.items():
        groups.setdefault((setup, None, hold), []).extend(observations)

    summary = {}
    for group, observations in groups.items():
        dates, returns, beats_spy = zip(*observations)
        n_dates = len(set(dates))
        result = dict(count=len(returns), n_dates=n_dates, start=min(dates).date(), end=max(dates).date(),
                      same_grade=group[1] is not None)
        if len(returns) >= MIN_SAMPLES and n_dates >= MIN_SIGNAL_DATES:
            p10, median, p90 = np.quantile(returns, [0.1, 0.5, 0.9])
            result.update(p10=p10, median=median, p90=p90, beat_spy=np.mean(beats_spy))
        summary[group] = result
    return summary


def scenarios_for(summary: dict, setup: str, rating: str) -> dict:
    results = {}
    for hold in HOLDS:
        exact = summary.get((setup, rating, hold))
        pooled = summary.get((setup, None, hold))
        if exact and "median" in exact:
            results[hold] = exact
        elif pooled and "median" in pooled:
            results[hold] = pooled
        else:
            results[hold] = exact or pooled
    return results

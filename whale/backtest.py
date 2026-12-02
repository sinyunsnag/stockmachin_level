"""가격·거래량 신호를 다음 거래일 시가 진입, 시장 거래일 기준으로 검증한다.

수급 점수(기관/내부자)는 과거 시점 데이터를 구할 수 없어 제외한다.
주의: 유니버스가 '현재 상장 종목'이라 생존 편향이 있다 (상폐 종목 누락 → 성과가 다소 과대).
"""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from .config import StrategyConfig
from .data import BENCH
from .indicators import compute_features
from .scenarios import HOLDS, forward_returns, signal_windows
from .strategy import MIN_BARS, score_at


def run_backtest(data: dict[str, pd.DataFrame], cfg: StrategyConfig, holds=HOLDS,
                 step: int = 10, top: int = 10, min_score: float = 40.0) -> dict:
    benchmark = data[BENCH]
    benchmark_close = benchmark["Close"]
    holds = tuple(set(holds))
    windows = signal_windows(benchmark, holds, step, start=MIN_BARS + 10)
    windows = {day: window for day, window in windows.items() if len(window[1]) == len(holds)}
    dates = list(windows)
    candidates = defaultdict(list)
    recs = []
    n_tickers = 0

    def record(day, group, outcomes):
        recs.extend((day, group, hold, ret, ret - spy_ret) for hold, ret, spy_ret in outcomes)

    for ticker, prices in data.items():
        if ticker == BENCH or len(prices) <= MIN_BARS:
            continue
        n_tickers += 1
        features = compute_features(prices, cfg.spike_mult, benchmark_close)
        for day, i in zip(dates, features.index.get_indexer(dates)):
            if i < MIN_BARS:
                continue
            close = features["close"].iat[i]
            if not (cfg.min_price <= close <= cfg.max_price
                    and features["dollar_vol50"].iat[i] >= cfg.min_dollar_volume):
                continue
            signal = score_at(features, i, cfg)
            outcomes = list(forward_returns(prices, *windows[day]))
            record(day, "유동성 유니버스 평균", outcomes)
            if signal.passed:
                record(day, "바닥권 필터만 통과", outcomes)
                if signal.total >= min_score:
                    candidates[day].append((signal.total, ticker, outcomes))

    for day, (_, exits) in windows.items():
        record(day, BENCH, ((hold, ret, ret) for hold, _, ret in exits))
        ranked = sorted(candidates[day], key=lambda row: (-row[0], row[1]))
        for _, _, outcomes in ranked[:top]:
            record(day, f"전략 상위 {top}", outcomes)

    df = pd.DataFrame(recs, columns=["date", "group", "hold", "ret", "excess"])
    summary = df.groupby(["hold", "group"], as_index=False).agg(
        signals=("ret", "size"), observed=("ret", "count"), mean=("ret", "mean"), median=("ret", "median"),
        win_rate=("ret", lambda s: (s.dropna() > 0).mean()), p10=("ret", lambda s: s.quantile(0.1)),
        spy_excess=("excess", "mean"),
    )
    return dict(summary=summary, n_dates=len(dates),
                start=str(dates[0].date()) if dates else "", end=str(dates[-1].date()) if dates else "",
                n_tickers=n_tickers)

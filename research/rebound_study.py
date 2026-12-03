"""급락주 선별에 실적을 추가했을 때 2~3개 종목의 1년 결과가 달라지는지 비교한다."""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from research.long_data import OUT
from research.long_signals import STEP, member_mask
from whale.indicators import compute_features
from whale.rebound import FINAL_TARGET, HOLD_DAYS, PARTIAL_TARGET, qualifies, rebound_config
from whale.rebound_evidence import attach_earnings, prioritize
from whale.strategy import MIN_BARS, score_at

START, END = "2016-01-01", "2025-11-30"
FEE = 0.0015


def exit_returns(path: pd.DataFrame) -> dict | None:
    """첫 시가 진입, 목표가 도달 시 청산, 공백 시 목표가를 보수적으로 평가한다."""
    entry = path["Open"].iat[0]
    if not np.isfinite(entry) or entry <= 0:
        return None
    terminal = path["Close"].iat[-1]
    terminal = terminal if np.isfinite(terminal) and terminal > 0 else 0.0
    costs = (1 - FEE) / (1 + FEE)
    returns, reached = [], []
    for target in (PARTIAL_TARGET, FINAL_TARGET):
        limit = entry * (1 + target)
        hits = np.flatnonzero(path["High"].to_numpy() >= limit)
        if len(hits):
            opening = path["Open"].iat[hits[0]]
            exit_price = max(limit, opening) if np.isfinite(opening) else limit
        else:
            exit_price = terminal
        returns.append(exit_price / entry * costs - 1)
        reached.append(bool(len(hits)))
    return dict(full=returns[1], staged=sum(returns) / 2, hit100=reached[1],
                low50=terminal == 0 or bool((path["Close"] <= entry / 2).any()),
                missing_exit=terminal == 0)


def historical_candidates(data: dict[str, pd.DataFrame], membership: pd.DataFrame) -> pd.DataFrame:
    """진입 시가를 보기 전에 날짜별 후보를 확정한다."""
    cfg = rebound_config()
    benchmark = data["SPY"]["Close"]
    dates = benchmark.index[MIN_BARS + 60:len(benchmark) - HOLD_DAYS:STEP]
    dates = dates[(dates >= START) & (dates <= END)]
    rows = []
    for ticker, spans in membership.groupby("ticker"):
        bars = data.get(ticker)
        if bars is None:
            continue
        positions = bars.index.get_indexer(dates)
        close = bars["Close"].reindex(dates)
        eligible = member_mask(spans, dates) & (positions >= MIN_BARS) & close.between(cfg.min_price, cfg.max_price)
        if not eligible.any():
            continue
        features = compute_features(bars, cfg.spike_mult, benchmark)
        drawdown = 1 - close / features["h52"].reindex(dates)
        liquid = features["dollar_vol50"].reindex(dates) >= cfg.min_dollar_volume
        for j in np.flatnonzero(eligible & liquid & (drawdown >= cfg.min_drawdown)):
            score = score_at(features, positions[j], cfg)
            if score.passed:
                rows.append((dates[j], ticker, score.score100, qualifies(score, cfg)))
    return pd.DataFrame(rows, columns=["date", "ticker", "score", "technical_pass"]).sort_values(
        ["date", "score", "ticker"], ascending=[True, False, True])


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    data = pd.read_pickle(OUT / "prices.pkl")
    candidates = historical_candidates(data, pd.read_pickle(OUT / "membership.pkl"))
    ranked = {
        "가격·거래량": candidates[candidates.technical_pass],
        "실적 우선": prioritize(attach_earnings(candidates, pd.read_pickle(OUT / "earnings.pkl"))),
    }
    dates = sorted(set().union(*(set(panel.date) for panel in ranked.values())))
    groups = {name: {day: group.ticker.head(3).tolist() for day, group in panel.groupby("date")}
              for name, panel in ranked.items()}
    spy = data["SPY"]
    calendar = spy.index
    prices = {}
    records, baskets = [], []
    for day in dates:
        i = calendar.get_loc(day)
        start, end = i + 1, i + HOLD_DAYS
        spy_ret = spy["Close"].iat[end] / spy["Open"].iat[start] * (1 - FEE) / (1 + FEE) - 1
        results = {}
        for name, daily in groups.items():
            outcomes = []
            for ticker in daily.get(day, []):
                if ticker not in prices:
                    prices[ticker] = data[ticker].reindex(calendar)
                if ticker not in results:
                    results[ticker] = exit_returns(prices[ticker].iloc[start:end + 1])
                outcome = results[ticker]
                outcomes.append(outcome)
                if outcome is not None:
                    records.append(dict(mode=name, **outcome))
            for slots in (2, 3):
                filled = [o for o in outcomes[:slots] if o is not None]
                baskets.append(dict(mode=name, date=day, slots=slots, filled=len(filled), spy=spy_ret,
                                    full=sum(o["full"] for o in filled) / slots,
                                    staged=sum(o["staged"] for o in filled) / slots))

    history, portfolio = pd.DataFrame(records), pd.DataFrame(baskets)
    print(f"종가 전 공개된 실적만 반영 · {START}~{END} · 공통 신호일 {len(dates)}일 · 편도 비용 {FEE:.2%}")
    for name, trades in history.groupby("mode", sort=False):
        print(f"{name} 상위3 관측 {len(trades)}건 · 1년 내 +100% 도달 {trades.hit100.mean():.1%} · "
              f"종가 -50% 경험 {trades.low50.mean():.1%} · 만기 결측 {trades.missing_exit.sum()}건")
    for (name, slots), group in portfolio.groupby(["mode", "slots"], sort=False):
        for label, sample in (("전체", group), ("2024년 10월 이전", group[group.date < "2024-10-01"])):
            print(f"{name} {slots}칸 · {label} {len(sample)}일 · 평균 {sample.filled.mean():.2f}칸 체결 · "
                  f"1년 평균 100% 일괄 {sample.full.mean():+.1%} / 50%·100% 분할 {sample.staged.mean():+.1%} / "
                  f"SPY {sample.spy.mean():+.1%}")


if __name__ == "__main__":
    main()

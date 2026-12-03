from datetime import date

import numpy as np
import pandas as pd
import pytest

from research.residual_momentum import TOP, leveraged_spy, simulate
from whale.momentum import monthly_plan, scores, select_ranked


def test_residual_rank_ignores_recent_and_future_observations():
    dates = pd.bdate_range("2020-01-01", periods=600)
    i = 540
    rng = np.random.default_rng(21)
    market = pd.Series(rng.normal(0, 0.01, len(dates)), index=dates)
    close = (market + rng.normal(0, 0.003, len(dates))).cumsum().map(np.exp)
    original = scores(close, market)

    changed = close.copy()
    changed.iloc[i - 20:] *= 3
    for before, after in zip(original, scores(changed, market)):
        assert np.isfinite(before.iat[i])
        assert after.iat[i] == pytest.approx(before.iat[i])


def test_monthly_selection_keeps_existing_position_inside_hold_band():
    ranked = list(range(1, 25))
    assert select_ranked(ranked, {16, 22}) == [16, *range(1, 10)]


def test_monthly_plan_uses_last_month_members_and_reserves_unscored_holding(monkeypatch):
    dates = pd.to_datetime(["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"])
    data = {
        "SPY": pd.DataFrame({"Close": [500, 500, 500, 500]}, index=dates),
        "AAA": pd.DataFrame({"Close": [1, 2, 100, 100]}, index=dates),
        "BBB": pd.DataFrame({"Close": [1, 3, 500, 500]}, index=dates),
    }
    spans = pd.DataFrame({
        "ticker": ["AAA", "BBB", "MISSING", "FORMER"],
        "start": pd.to_datetime(["2020-01-01", "2026-12-01", "2020-01-01", "2020-01-01"]),
        "end": pd.to_datetime(["2030-01-01", "2030-01-01", "2030-01-01", "2026-11-30"]),
    })
    monkeypatch.setattr("whale.momentum.scores", lambda close, _: (close, close))
    plan = monthly_plan(data, spans, {"MISSING", "FORMER"}, date(2026, 12, 3))
    assert plan["as_of"] == date(2026, 11, 30) and plan["first_session"] == date(2026, 12, 1)
    assert plan["positions"] == [{"ticker": "AAA", "rank": 1, "score": 2.0, "held": False}]
    assert plan["pending"] == ["MISSING"]
    assert plan["exits"] == [{"ticker": "FORMER", "rank": None}]


def test_unfilled_open_is_cash_and_next_close_is_marked_with_cost():
    dates = pd.bdate_range("2020-01-01", periods=2)
    opens = pd.DataFrame({"A": [100.0, 110.0], "B": [np.nan, 100.0]}, index=dates)
    closes = pd.DataFrame({"SPY": [999.0, 999.0], "B": [200.0, 200.0], "A": [110.0, 110.0]}, index=dates)
    fee = 0.0015
    result = simulate(opens, closes, {0: np.array([0, 1])}, fee)
    expected = 1 + (0.10 - fee) / TOP
    assert result.nav.tolist() == pytest.approx([expected, expected])


def test_leveraged_spy_charges_initial_fee_and_borrowing_over_weekend():
    dates = pd.to_datetime(["2020-02-07", "2020-02-10"])
    spy = pd.DataFrame({"Open": [100.0, 100.0], "Close": [100.0, 100.0]}, index=dates)
    fedfunds = pd.Series([0.0], index=pd.to_datetime(["2020-01-31"]))
    fee = 0.0015
    nav = leveraged_spy(spy, [0], fedfunds, fee=fee, spread=0.365)
    first = 1 / (1 + 1.25 * fee)
    assert nav.tolist() == pytest.approx([first, first * (1.25 - 0.25 * 1.001 ** 3)])

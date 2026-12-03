import numpy as np
import pandas as pd
import pytest

from whale.backtest import run_backtest
from whale.config import StrategyConfig
from whale.indicators import compute_features, obv, rsi
from whale.outlook import _market_returns, _monthly_close, market_baseline, real_price
from whale.scenarios import historical_samples, scenarios_for, signal_windows, summarize_samples
from whale.sector import market_breadth
from whale.strategy import MIN_BARS, PriceScore, score_at, trade_plan


def _frame(close: np.ndarray, up_vol: float, dn_vol: float, close_loc: float = 0.0) -> pd.DataFrame:
    """close_loc: 종가가 일중 범위 어디서 끝나는지 (-1 저가 ~ +1 고가)."""
    idx = pd.bdate_range("2024-01-01", periods=len(close))
    rng = close * 0.03
    mid = close - close_loc * rng / 2
    high, low = mid + rng / 2, mid - rng / 2
    chg = np.diff(close, prepend=close[0])
    vol = np.where(chg > 0, up_vol, dn_vol).astype(float)
    return pd.DataFrame({"Open": close, "High": high, "Low": low, "Close": close, "Volume": vol}, index=idx)


def _bottoming_path(seed: int = 0) -> np.ndarray:
    """100 → 40 급락 후 약 120일 횡보 (바닥 다지기)."""
    rng = np.random.default_rng(seed)
    fall = np.linspace(100, 40, 160)
    base = 42 + rng.normal(0, 0.8, 140)
    return np.concatenate([fall, base])


def test_rsi_bounds_and_obv_direction():
    c = pd.Series(np.linspace(10, 20, 50))
    r = rsi(c).dropna()
    assert r.between(0, 100).all() and r.iloc[-1] == 100
    o = obv(c, pd.Series(np.ones(50)))
    assert o.iloc[-1] == 49


def test_accumulation_scores_higher_than_distribution():
    cfg = StrategyConfig()
    path = _bottoming_path()
    acc = compute_features(_frame(path, up_vol=2e6, dn_vol=0.8e6, close_loc=0.6))
    dist = compute_features(_frame(path, up_vol=0.8e6, dn_vol=2e6, close_loc=-0.6))
    s_acc = score_at(acc, len(acc) - 1, cfg)
    s_dist = score_at(dist, len(dist) - 1, cfg)
    assert s_acc.passed and s_dist.passed
    assert s_acc.whale > s_dist.whale + 15
    assert any("OBV" in r for r in s_acc.reasons)


def test_filters():
    cfg = StrategyConfig()
    # 계속 오르는 종목 → 바닥권 아님
    up = compute_features(_frame(np.linspace(20, 80, 300), 1e6, 1e6))
    assert score_at(up, 299, cfg).fail_reason.startswith("바닥권 아님")
    # 방금 신저가 → 떨어지는 칼날
    knife = compute_features(_frame(np.linspace(100, 30, 300), 1e6, 1e6))
    assert score_at(knife, 299, cfg).fail_reason.startswith("신저가 진행 중")
    # 거래대금 부족
    thin = compute_features(_frame(_bottoming_path(), 1e4, 1e4))
    assert score_at(thin, 299, cfg).fail_reason == "거래대금 부족"
    # strict=False 면 필터 실패여도 점수 계산
    loose = score_at(knife, 299, cfg, strict=False)
    assert not loose.passed and "pivot" in loose.metrics


def test_no_lookahead():
    """i 시점 점수는 i 이후 데이터가 바뀌어도 동일해야 한다."""
    cfg = StrategyConfig()
    df = _frame(_bottoming_path(), 2e6, 1e6, 0.3)
    i = 260
    a = score_at(compute_features(df), i, cfg)
    df2 = df.copy()
    df2.iloc[i + 1:, :4] *= 3
    b = score_at(compute_features(df2), i, cfg)
    assert a.total == pytest.approx(b.total)


def test_recent_retest_of_same_low_resets_bottom_maturity():
    cfg = StrategyConfig()
    df = _frame(_bottoming_path(), 2e6, 1e6, 0.6)
    i = len(df) - 1
    assert score_at(compute_features(df), i, cfg).passed
    df.loc[df.index[i - 2], "Low"] = df["Low"].min()
    signal = score_at(compute_features(df), i, cfg)
    assert not signal.passed
    assert signal.metrics["days_since_low"] == 2


def test_trade_plan_sane():
    cfg = StrategyConfig()
    f = compute_features(_frame(_bottoming_path(), 2e6, 1e6, 0.3))
    p = trade_plan(score_at(f, len(f) - 1, cfg).metrics)
    assert p["stop"] < p["entry"] < p["target1"] <= p["target2"]
    assert 0 < p["risk_pct"] <= 0.5


def test_historical_samples_use_next_open_and_available_market_exit(monkeypatch):
    dates = pd.bdate_range("2024-01-01", periods=MIN_BARS + 61)
    i = MIN_BARS
    benchmark = pd.DataFrame({"Open": 100.0, "Close": 104.0}, index=dates)
    stock = pd.DataFrame({"Open": 50.0, "Close": 60.0}, index=dates).drop(dates[i + 60])
    windows = signal_windows(benchmark)
    assert windows[dates[i]][0] == dates[i + 1]
    assert windows[dates[i]][1][1][1] == dates[i + 60]
    assert all(len(exits) == 1 for _, exits in list(windows.values())[1:])

    score = PriceScore(True, whale=40, bottom=24, metrics={"setup": "장기 바닥형"})
    monkeypatch.setattr("whale.scenarios.score_at", lambda features, row, cfg: score)
    observations = list(historical_samples(stock, stock, {dates[i]: windows[dates[i]]}, StrategyConfig()))
    [(group, (signal_day, ret, beat_spy))] = observations
    assert group == ("장기 바닥형", "A", 20)
    assert signal_day == dates[i]
    assert ret == pytest.approx(0.20)
    assert beat_spy


def test_scenario_summary_reports_dates_and_suppresses_thin_cohorts():
    dates = pd.bdate_range("2024-01-01", periods=5)
    summary = summarize_samples({
        ("장기 바닥형", "A", 20): [(date, 0.15, True) for date in dates for _ in range(6)],
        ("장기 바닥형", "A", 60): [(dates[0], 0.15, True)] * 30,
    })
    sample = summary[("장기 바닥형", "A", 20)]
    assert sample["count"] == 30 and sample["n_dates"] == 5
    assert sample["start"] == dates[0].date() and sample["end"] == dates[-1].date()
    assert sample["median"] == 0.15 and sample["beat_spy"] == 1
    assert "median" not in summary[("장기 바닥형", "A", 60)]
    assert scenarios_for(summary, "장기 바닥형", "A")[20]["same_grade"]
    fallback = scenarios_for(summary, "장기 바닥형", "B")
    assert fallback[20]["median"] == 0.15 and not fallback[20]["same_grade"]
    assert "median" not in fallback[60]


def test_market_breadth_uses_same_trade_dates_and_counts_available_sectors():
    dates = pd.bdate_range("2024-01-01", periods=201)
    spy = pd.DataFrame({"Close": [100] * 200 + [110]}, index=dates)
    strong = pd.DataFrame({"Close": [100] * 200 + [121]}, index=dates)
    breadth = market_breadth({"SPY": spy, "RSP": strong, "RSPT": strong, "RSPH": spy.iloc[:-1], "RSPS": spy})
    assert breadth["spy_200_gap"] == pytest.approx(110 / 100.05 - 1)
    assert breadth["rsp_20"] == pytest.approx(0.10)
    assert breadth["rsp_63"] == pytest.approx(0.10)
    assert (breadth["sectors_ahead"], breadth["sectors_observed"], breadth["sectors_total"]) == (1, 2, 11)


def test_backtest_keeps_ranked_signal_with_missing_exit(monkeypatch):
    n = MIN_BARS + 10 + 61
    spy = _frame(np.full(n, 110.0), 1e6, 1e6).assign(Open=100.0)
    rank_one = _frame(np.full(n, 60.0), 1e6, 1e6).assign(Open=40.0).iloc[:-1]
    rank_two = _frame(np.full(n, 70.0), 1e6, 1e6)

    def score(features, i, cfg):
        return PriceScore(True, whale=40 if features["close"].iat[i] == 60 else 35)

    monkeypatch.setattr("whale.backtest.score_at", score)
    summary = run_backtest({"SPY": spy, "A": rank_one, "B": rank_two}, StrategyConfig(), top=1,
                           min_score=30)["summary"]
    ranked = summary[summary["group"] == "전략 상위 1"].set_index("hold")
    assert ranked.loc[20, "mean"] == pytest.approx(0.50)
    assert ranked.loc[20, "spy_excess"] == pytest.approx(0.40)
    assert ranked.loc[60, "signals"] == 1 and ranked.loc[60, "observed"] == 0
    assert pd.isna(ranked.loc[60, "mean"])


def test_market_windows_do_not_skip_missing_calendar_month():
    dates = pd.date_range("2020-01-31", periods=25, freq="ME")
    monthly = pd.Series(0.01, index=dates).drop(dates[6])
    fwd = _market_returns(monthly)["fwd12"]
    assert pd.isna(fwd.loc[dates[0]])
    assert fwd.loc[dates[6]] == pytest.approx(1.01 ** 12 - 1)
    assert fwd.loc[dates[12]] == pytest.approx(1.01 ** 12 - 1)
    assert pd.isna(fwd.loc[dates[13]])
    assert market_baseline(fwd)["count"] == 7


def test_current_month_price_does_not_enter_monthly_history(monkeypatch):
    today = pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize()
    current = today.replace(day=1)
    previous = current - pd.offsets.MonthBegin()
    quotes = pd.DataFrame({"Close": [100.0, 135.0]}, index=[previous, current])
    monkeypatch.setattr("whale.outlook.yf.download", lambda *args, **kwargs: quotes)
    monthly = _monthly_close("SPY")
    assert monthly.tolist() == [100.0]
    assert monthly.index[0] == current - pd.Timedelta(days=1)


def test_real_price_uses_previous_month_cpi_when_splicing(monkeypatch):
    dates = pd.date_range("2020-01-31", periods=3, freq="ME")
    prices = pd.Series([100.0, 120.0, 144.0], index=dates)
    cpi = pd.Series([100.0, 120.0, 150.0], index=dates)
    shiller_sample = pd.DataFrame({"price": prices, "cpi": cpi}).iloc[:2]
    monkeypatch.setattr("whale.outlook.shiller", lambda: shiller_sample)
    monkeypatch.setattr("whale.outlook.fred", lambda _: cpi)
    monkeypatch.setattr("whale.outlook._monthly_close", lambda _: prices)
    assert real_price().tolist() == pytest.approx([1.20, 1.20])


def test_timing_rules_stay_invested_unless_both_signals_fall():
    from whale.timing import rules
    idx = pd.date_range("2000-01-31", periods=30, freq="ME")
    rf = pd.Series(0.002, index=idx)
    up = pd.Series(0.02, index=idx)
    sig = rules(up, rf)
    assert sig["둘 다 하락 시 현금 (기본)"].iloc[12:].all()
    crash = pd.Series([0.02] * 15 + [-0.08] * 15, index=idx)
    sig = rules(crash, rf)
    both = sig["둘 다 하락 시 현금 (기본)"]
    assert not both.iloc[-1] and not sig["10개월선"].iloc[-1] and not sig["12개월 모멘텀"].iloc[-1]
    # 하락 첫 달에는 아직 두 신호가 모두 꺾이지 않는다 (미래 정보 없음)
    assert both.iloc[15]

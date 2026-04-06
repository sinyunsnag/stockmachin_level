import pytest

from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.market import PriceBar
from app.models.strategy import BacktestRequest, StrategyRunRequest
from app.services.strategies.coin.short_term import CoinShortTermStrategy
from app.services.strategy_engine_service import StrategyEngineService
from app.core.config import AppSettings
from datetime import UTC, datetime, timedelta


@pytest.mark.asyncio
async def test_short_term_strategy_generates_enter_or_hold(
    strategy_engine: StrategyEngineService,
) -> None:
    request = StrategyRunRequest(
        market=MarketType.KR_STOCK,
        horizon=HorizonType.SHORT_TERM,
        symbols=["005930"],
    )
    response = await strategy_engine.run(request)

    assert len(response.signals) == 1
    assert response.signals[0].market == MarketType.KR_STOCK
    assert response.signals[0].horizon == HorizonType.SHORT_TERM
    assert response.signals[0].action in {SignalAction.ENTER, SignalAction.HOLD, SignalAction.EXIT}


@pytest.mark.asyncio
async def test_backtest_returns_result_items(strategy_engine: StrategyEngineService) -> None:
    request = BacktestRequest(
        market=MarketType.US_STOCK,
        horizon=HorizonType.LONG_TERM,
        symbols=["AAPL", "MSFT"],
        start_date="2024-01-01",
        end_date="2024-12-31",
    )
    response = await strategy_engine.backtest(request)

    assert response.market == MarketType.US_STOCK
    assert len(response.results) == 2
    assert all(item.symbol in {"AAPL", "MSFT"} for item in response.results)


@pytest.mark.asyncio
async def test_coin_strategy_is_disabled_by_default(strategy_engine: StrategyEngineService) -> None:
    request = StrategyRunRequest(
        market=MarketType.COIN,
        horizon=HorizonType.SHORT_TERM,
        symbols=["BTCUSDT"],
    )
    response = await strategy_engine.run(request)

    assert len(response.signals) == 1
    assert response.signals[0].strategy_key == "COIN_SHORT_TERM_DISABLED"
    assert response.signals[0].action == SignalAction.HOLD


@pytest.mark.asyncio
async def test_coin_long_term_is_not_configured(strategy_engine: StrategyEngineService) -> None:
    with pytest.raises(ValueError, match="No strategy configured"):
        await strategy_engine.run(
            StrategyRunRequest(
                market=MarketType.COIN,
                horizon=HorizonType.LONG_TERM,
                symbols=["KRW-BTC"],
            )
        )


def test_coin_short_term_can_exit_on_downtrend() -> None:
    strategy = CoinShortTermStrategy()
    settings = AppSettings(
        coin_enabled=True,
        coin_swing={
            "trend_ema_fast_window": 5,
            "trend_ema_slow_window": 20,
            "intraday_ema_window": 5,
            "atr_window": 5,
            "volume_window": 5,
            "bars_per_day": 1,
            "min_setup_score": 0.5,
        },
    )
    prices = [120, 118, 116, 114, 112, 110, 108, 106, 104, 102, 100, 98]
    now = datetime.now(UTC)
    bars = [
        PriceBar(
            symbol="KRW-BTC",
            market=MarketType.COIN,
            timestamp=now - timedelta(hours=(len(prices) - idx) * 4),
            open=price + 0.5,
            high=price + 1.0,
            low=price - 1.0,
            close=price,
            volume=1000 + idx * 5,
        )
        for idx, price in enumerate(prices)
    ]
    signal = strategy.generate_signal(symbol="KRW-BTC", prices=prices, settings=settings, bars=bars)
    assert signal.action == SignalAction.EXIT

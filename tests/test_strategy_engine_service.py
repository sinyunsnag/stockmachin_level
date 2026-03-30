import pytest

from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.strategy import BacktestRequest, StrategyRunRequest
from app.services.strategies.coin.short_term import CoinShortTermStrategy
from app.services.strategy_engine_service import StrategyEngineService
from app.core.config import AppSettings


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
    settings = AppSettings(coin_enabled=True)
    prices = [100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89]
    signal = strategy.generate_signal(symbol="KRW-BTC", prices=prices, settings=settings)
    assert signal.action == SignalAction.EXIT

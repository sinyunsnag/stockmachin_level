import pytest

from app.models.enums import HorizonType, MarketType, OrderSide
from app.models.strategy import StrategyRunResponse, StrategySignal
from app.models.trading import OrderRequest, PortfolioSnapshot, RunOnceRequest
from app.services.risk_service import RiskService
from app.services.scheduler_service import SchedulerService


@pytest.mark.asyncio
async def test_scheduler_run_once_dry_run_returns_preview_orders(
    scheduler_service: SchedulerService,
) -> None:
    request = RunOnceRequest(
        markets=[MarketType.KR_STOCK],
        horizons=[HorizonType.SHORT_TERM],
        dry_run=True,
    )
    result = await scheduler_service.run_once(request)

    assert result.dry_run is True
    assert result.signal_count >= 1
    assert result.order_count >= 0


@pytest.mark.asyncio
async def test_scheduler_skips_when_market_regime_is_bad(
    scheduler_service: SchedulerService,
) -> None:
    scheduler_service._settings.market_regime.min_avg_return_ratio = 1.0
    request = RunOnceRequest(
        markets=[MarketType.KR_STOCK],
        horizons=[HorizonType.SHORT_TERM],
        dry_run=True,
    )
    result = await scheduler_service.run_once(request)

    assert result.signal_count == 0
    assert result.order_count == 0


def test_risk_guard_blocks_duplicate_idempotency(risk_service: RiskService) -> None:
    order = OrderRequest(
        symbol="005930",
        market=MarketType.KR_STOCK,
        horizon=HorizonType.SHORT_TERM,
        side=OrderSide.BUY,
        quantity=1,
        idempotency_key="dup-1",
    )
    portfolio = PortfolioSnapshot(total_equity=10_000_000, daily_pnl_ratio=0.0, positions=[])
    assert risk_service.validate_order(order, portfolio, last_price=1000) is True
    risk_service.mark_idempotency_key(order.idempotency_key)
    assert risk_service.validate_order(order, portfolio, last_price=1000) is False


def test_risk_guard_accepts_coin_quote_amount(risk_service: RiskService) -> None:
    order = OrderRequest(
        symbol="KRW-BTC",
        market=MarketType.COIN,
        horizon=HorizonType.SHORT_TERM,
        side=OrderSide.BUY,
        quantity=0,
        quote_amount=10000,
        idempotency_key="coin-krw-buy-1",
    )
    portfolio = PortfolioSnapshot(total_equity=10_000_000, daily_pnl_ratio=0.0, positions=[])
    assert risk_service.validate_order(order, portfolio, last_price=0) is True


def test_risk_guard_blocks_weekly_loss_limit(risk_service: RiskService) -> None:
    order = OrderRequest(
        symbol="KRW-BTC",
        market=MarketType.COIN,
        horizon=HorizonType.SHORT_TERM,
        side=OrderSide.BUY,
        quantity=0,
        quote_amount=10000,
        idempotency_key="coin-weekly-loss-1",
    )
    portfolio = PortfolioSnapshot(
        total_equity=10_000_000,
        daily_pnl_ratio=0.0,
        weekly_pnl_ratio=-0.1,
        positions=[],
    )
    assert risk_service.validate_order(order, portfolio, last_price=0) is False


def test_risk_guard_blocks_when_max_positions_reached(risk_service: RiskService) -> None:
    order = OrderRequest(
        symbol="KRW-ADA",
        market=MarketType.COIN,
        horizon=HorizonType.SHORT_TERM,
        side=OrderSide.BUY,
        quantity=0,
        quote_amount=10000,
        idempotency_key="coin-max-positions-1",
    )
    portfolio = PortfolioSnapshot(
        total_equity=10_000_000,
        daily_pnl_ratio=0.0,
        positions=[
            {
                "symbol": "KRW-BTC",
                "market": MarketType.COIN,
                "quantity": 0.1,
                "avg_price": 100000000,
                "current_price": 101000000,
                "pnl_ratio": 0.01,
                "horizon": HorizonType.SHORT_TERM,
            },
            {
                "symbol": "KRW-ETH",
                "market": MarketType.COIN,
                "quantity": 1.0,
                "avg_price": 5000000,
                "current_price": 5100000,
                "pnl_ratio": 0.02,
                "horizon": HorizonType.SHORT_TERM,
            },
        ],
    )
    assert risk_service.validate_order(order, portfolio, last_price=0) is False


def test_stock_buy_quantity_is_sized_by_notional(order_execution_service) -> None:
    strategy_response = StrategyRunResponse(
        market=MarketType.KR_STOCK,
        horizon=HorizonType.SHORT_TERM,
        signals=[
            StrategySignal(
                strategy_key="KR_SHORT_TERM_MOMENTUM",
                symbol="005930",
                market=MarketType.KR_STOCK,
                horizon=HorizonType.SHORT_TERM,
                action="ENTER",
                score=0.1,
                reason="test enter",
            )
        ],
    )
    portfolio = PortfolioSnapshot(total_equity=10_000_000, daily_pnl_ratio=0.0, positions=[])
    orders = order_execution_service.build_orders_from_signals(
        strategy_response,
        portfolio=portfolio,
        last_price_map={"005930": 100000.0},
    )
    assert len(orders) == 1
    assert orders[0].quantity == 2.0


def test_stock_exit_skips_when_no_position(order_execution_service) -> None:
    strategy_response = StrategyRunResponse(
        market=MarketType.KR_STOCK,
        horizon=HorizonType.SHORT_TERM,
        signals=[
            StrategySignal(
                strategy_key="KR_SHORT_TERM_MOMENTUM",
                symbol="005930",
                market=MarketType.KR_STOCK,
                horizon=HorizonType.SHORT_TERM,
                action="EXIT",
                score=-0.1,
                reason="test exit",
            )
        ],
    )
    portfolio = PortfolioSnapshot(total_equity=10_000_000, daily_pnl_ratio=0.0, positions=[])
    orders = order_execution_service.build_orders_from_signals(
        strategy_response,
        portfolio=portfolio,
        last_price_map={"005930": 100000.0},
    )
    assert len(orders) == 0

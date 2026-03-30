import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import OrderEvent
from app.db.repositories.trading_event_repository import TradingEventRepository
from app.db.session import init_db
from app.models.enums import HorizonType, MarketType, OrderSide, SignalAction
from app.models.strategy import StrategySignal
from app.models.trading import OrderRequest, OrderResponse, PortfolioSnapshot, Position


@pytest.mark.asyncio
async def test_trading_event_repository_persists_scheduler_runs() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_db(engine)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository = TradingEventRepository(session_factory=session_factory)

    run_id = await repository.create_scheduler_run("TEST_JOB")
    await repository.finish_scheduler_run(run_id=run_id, status="SUCCESS")
    runs = await repository.list_recent_scheduler_runs()

    assert len(runs) == 1
    assert runs[0]["job_name"] == "TEST_JOB"
    assert runs[0]["status"] == "SUCCESS"
    await engine.dispose()


@pytest.mark.asyncio
async def test_trading_event_repository_saves_signals_orders_positions() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    await init_db(engine)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    repository = TradingEventRepository(session_factory=session_factory)

    await repository.save_signals(
        [
            StrategySignal(
                strategy_key="KR_SHORT_TERM_MOMENTUM",
                symbol="005930",
                market=MarketType.KR_STOCK,
                horizon=HorizonType.SHORT_TERM,
                action=SignalAction.ENTER,
                score=1.2,
                reason="test",
            )
        ]
    )
    order_request = OrderRequest(
        symbol="005930",
        market=MarketType.KR_STOCK,
        horizon=HorizonType.SHORT_TERM,
        side=OrderSide.BUY,
        quantity=1,
        idempotency_key="repo-test",
    )
    order_response = OrderResponse(
        order_id="ORDER-1",
        symbol="005930",
        market=MarketType.KR_STOCK,
        side=OrderSide.BUY,
        quantity=1,
        status="FILLED",
        message="ok",
    )
    await repository.save_orders([order_request], [order_response])
    await repository.save_single_order_event(
        response=order_response,
        idempotency_key="amend-ORDER-1",
        event_type="AMEND",
    )
    await repository.save_position_snapshot(
        PortfolioSnapshot(
            total_equity=1_000_000,
            daily_pnl_ratio=0.01,
            positions=[
                Position(
                    symbol="005930",
                    market=MarketType.KR_STOCK,
                    quantity=2,
                    avg_price=70000,
                    current_price=71000,
                    pnl_ratio=0.014,
                    horizon=HorizonType.LONG_TERM,
                )
            ],
        )
    )
    async with session_factory() as session:
        result = await session.execute(select(OrderEvent).order_by(OrderEvent.id.asc()))
        order_events = result.scalars().all()

    assert len(order_events) == 2
    assert order_events[0].event_type == "PLACE"
    assert order_events[1].event_type == "AMEND"
    runs = await repository.list_recent_scheduler_runs()
    assert runs == []
    await engine.dispose()

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, OrderSide
from app.models.market import MarketDataRequest, MarketDataResponse, PriceBar
from app.models.trading import (
    OrderAmendRequest,
    OrderCancelRequest,
    OrderRequest,
    OrderResponse,
    PortfolioSnapshot,
)
from app.services.brokers.base import BrokerProtocol
from app.services.market_data_service import MarketDataService
from app.services.monitoring_service import MonitoringService
from app.services.order_execution_service import OrderExecutionService
from app.services.portfolio_service import PortfolioService
from app.services.risk_service import RiskService
from app.services.scheduler_service import SchedulerService
from app.services.strategies.base import StrategyRegistry
from app.services.strategies.coin.short_term import CoinShortTermStrategy
from app.services.strategies.kr_stock.long_term import KrLongTermStrategy
from app.services.strategies.kr_stock.short_term import KrShortTermStrategy
from app.services.strategies.us_stock.long_term import UsLongTermStrategy
from app.services.strategies.us_stock.short_term import UsShortTermStrategy
from app.services.strategy_engine_service import StrategyEngineService


class MockBroker(BrokerProtocol):
    async def get_market_data(self, request: MarketDataRequest) -> MarketDataResponse:
        now = datetime.now(UTC)
        bars = []
        for i in range(request.lookback):
            close = 100 + i
            bars.append(
                PriceBar(
                    symbol=request.symbol,
                    market=request.market,
                    timestamp=now - timedelta(days=request.lookback - i),
                    open=close - 1,
                    high=close + 1,
                    low=close - 2,
                    close=close,
                    volume=1000 + i,
                )
            )
        return MarketDataResponse(symbol=request.symbol, market=request.market, bars=bars)

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        return OrderResponse(
            order_id="T-ORDER-1",
            symbol=request.symbol,
            market=request.market,
            side=request.side,
            quantity=request.quantity,
            status="FILLED",
            message="mock filled",
        )

    async def amend_order(self, request: OrderAmendRequest) -> OrderResponse:
        return OrderResponse(
            order_id=request.order_id,
            symbol=request.symbol,
            market=request.market,
            side=OrderSide.BUY,
            quantity=request.quantity,
            status="AMENDED",
            message="mock amended",
        )

    async def cancel_order(self, request: OrderCancelRequest) -> OrderResponse:
        return OrderResponse(
            order_id=request.order_id,
            symbol=request.symbol,
            market=request.market,
            side=OrderSide.BUY,
            quantity=request.quantity,
            status="CANCELED",
            message="mock canceled",
        )

    async def get_portfolio(self) -> PortfolioSnapshot:
        return PortfolioSnapshot(
            total_equity=10_000_000,
            daily_pnl_ratio=0.0,
            positions=[
                {
                    "symbol": "005930",
                    "market": MarketType.KR_STOCK,
                    "quantity": 10,
                    "avg_price": 70000,
                    "current_price": 71000,
                    "pnl_ratio": 0.014,
                    "horizon": HorizonType.LONG_TERM,
                }
            ],
        )


class InMemoryTradingEventRepository:
    def __init__(self):
        self._runs: list[dict] = []

    async def save_signals(self, signals):
        return None

    async def save_orders(self, order_requests, order_responses):
        return None

    async def save_single_order_event(self, *, response, idempotency_key: str, event_type: str):
        return None

    async def save_position_snapshot(self, snapshot):
        return None

    async def create_scheduler_run(self, job_name: str) -> int:
        run_id = len(self._runs) + 1
        self._runs.append(
            {
                "id": run_id,
                "job_name": job_name,
                "started_at": datetime.now(UTC),
                "ended_at": None,
                "status": "RUNNING",
                "error_message": "",
            }
        )
        return run_id

    async def finish_scheduler_run(self, run_id: int, status: str, error_message: str = "") -> None:
        for run in self._runs:
            if run["id"] == run_id:
                run["status"] = status
                run["error_message"] = error_message
                run["ended_at"] = datetime.now(UTC)
                return

    async def list_recent_scheduler_runs(self, limit: int = 20):
        return list(reversed(self._runs[-limit:]))


@pytest.fixture
def settings() -> AppSettings:
    return AppSettings(kis_mock_enabled=True)


@pytest.fixture
def mock_broker() -> MockBroker:
    return MockBroker()


@pytest.fixture
def strategy_engine(settings: AppSettings, mock_broker: MockBroker) -> StrategyEngineService:
    market_data_service = MarketDataService(mock_broker)
    strategy_registry = StrategyRegistry(
        strategies=[
            KrShortTermStrategy(),
            KrLongTermStrategy(),
            UsShortTermStrategy(),
            UsLongTermStrategy(),
            CoinShortTermStrategy(),
        ]
    )
    return StrategyEngineService(
        market_data_service=market_data_service,
        settings=settings,
        strategy_registry=strategy_registry,
    )


@pytest.fixture
def risk_service(settings: AppSettings) -> RiskService:
    return RiskService(settings.risk)


@pytest.fixture
def order_execution_service(
    mock_broker: MockBroker,
    risk_service: RiskService,
    settings: AppSettings,
) -> OrderExecutionService:
    return OrderExecutionService(mock_broker, risk_service, settings)


@pytest.fixture
def scheduler_service(
    strategy_engine: StrategyEngineService,
    order_execution_service: OrderExecutionService,
    mock_broker: MockBroker,
    settings: AppSettings,
) -> SchedulerService:
    market_data_service = MarketDataService(mock_broker)
    portfolio_service = PortfolioService(mock_broker)
    event_repository = InMemoryTradingEventRepository()
    monitoring_service = MonitoringService()
    return SchedulerService(
        strategy_engine=strategy_engine,
        market_data_service=market_data_service,
        order_execution=order_execution_service,
        portfolio_service=portfolio_service,
        event_repository=event_repository,
        settings=settings,
        monitoring_service=monitoring_service,
    )

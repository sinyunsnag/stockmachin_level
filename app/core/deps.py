from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.config import AppSettings, get_settings
from app.db.repositories.trading_event_repository import TradingEventRepository
from app.db.session import create_engine, create_session_factory, init_db
from app.services.brokers.base import BrokerProtocol
from app.services.brokers.kis_adapter import KisBrokerAdapter
from app.services.brokers.routing_broker import RoutingBrokerAdapter
from app.services.brokers.upbit_adapter import UpbitBrokerAdapter
from app.services.market_data_service import MarketDataService
from app.services.monitoring_service import MonitoringService
from app.services.order_execution_service import OrderExecutionService
from app.services.portfolio_service import PortfolioService
from app.services.risk_service import RiskService
from app.services.scheduler_runtime_service import SchedulerRuntimeService
from app.services.scheduler_service import SchedulerService
from app.services.strategies.base import StrategyRegistry
from app.services.strategies.coin.short_term import CoinShortTermStrategy
from app.services.strategies.kr_stock.long_term import KrLongTermStrategy
from app.services.strategies.kr_stock.short_term import KrShortTermStrategy
from app.services.strategies.us_stock.long_term import UsLongTermStrategy
from app.services.strategies.us_stock.short_term import UsShortTermStrategy
from app.services.strategy_engine_service import StrategyEngineService


@lru_cache
def get_engine() -> AsyncEngine:
    return create_engine(get_settings())


@lru_cache
def get_session_factory() -> async_sessionmaker:
    return create_session_factory(get_engine())


def get_broker(settings: AppSettings = Depends(get_settings)) -> BrokerProtocol:
    return RoutingBrokerAdapter(
        stock_broker=KisBrokerAdapter(settings),
        coin_broker=UpbitBrokerAdapter(settings),
    )


def get_market_data_service(broker: BrokerProtocol = Depends(get_broker)) -> MarketDataService:
    return MarketDataService(broker)


def get_strategy_registry() -> StrategyRegistry:
    return StrategyRegistry(
        strategies=[
            KrShortTermStrategy(),
            KrLongTermStrategy(),
            UsShortTermStrategy(),
            UsLongTermStrategy(),
            CoinShortTermStrategy(),
        ]
    )


def get_strategy_engine_service(
    settings: AppSettings = Depends(get_settings),
    market_data_service: MarketDataService = Depends(get_market_data_service),
    strategy_registry: StrategyRegistry = Depends(get_strategy_registry),
) -> StrategyEngineService:
    return StrategyEngineService(
        market_data_service=market_data_service,
        settings=settings,
        strategy_registry=strategy_registry,
    )


def get_risk_service(settings: AppSettings = Depends(get_settings)) -> RiskService:
    return RiskService(settings.risk)


def get_order_execution_service(
    broker: BrokerProtocol = Depends(get_broker),
    risk_service: RiskService = Depends(get_risk_service),
    settings: AppSettings = Depends(get_settings),
) -> OrderExecutionService:
    return OrderExecutionService(broker=broker, risk_service=risk_service, settings=settings)


def get_portfolio_service(broker: BrokerProtocol = Depends(get_broker)) -> PortfolioService:
    return PortfolioService(broker=broker)


def get_trading_event_repository() -> TradingEventRepository:
    return TradingEventRepository(session_factory=get_session_factory())


@lru_cache
def get_monitoring_service() -> MonitoringService:
    return MonitoringService()


def get_scheduler_service(
    strategy_engine: StrategyEngineService = Depends(get_strategy_engine_service),
    market_data_service: MarketDataService = Depends(get_market_data_service),
    order_execution: OrderExecutionService = Depends(get_order_execution_service),
    portfolio_service: PortfolioService = Depends(get_portfolio_service),
    event_repository: TradingEventRepository = Depends(get_trading_event_repository),
    settings: AppSettings = Depends(get_settings),
    monitoring_service: MonitoringService = Depends(get_monitoring_service),
) -> SchedulerService:
    return SchedulerService(
        strategy_engine=strategy_engine,
        market_data_service=market_data_service,
        order_execution=order_execution,
        portfolio_service=portfolio_service,
        event_repository=event_repository,
        settings=settings,
        monitoring_service=monitoring_service,
    )


@lru_cache
def get_scheduler_runtime() -> SchedulerRuntimeService:
    settings = get_settings()
    stock_broker = KisBrokerAdapter(settings)
    coin_broker = UpbitBrokerAdapter(settings)
    routing_broker = RoutingBrokerAdapter(stock_broker=stock_broker, coin_broker=coin_broker)
    return SchedulerRuntimeService(
        scheduler_service=SchedulerService(
            strategy_engine=StrategyEngineService(
                market_data_service=MarketDataService(routing_broker),
                settings=settings,
                strategy_registry=get_strategy_registry(),
            ),
            market_data_service=MarketDataService(routing_broker),
            order_execution=OrderExecutionService(
                broker=routing_broker,
                risk_service=RiskService(settings.risk),
                settings=settings,
            ),
            portfolio_service=PortfolioService(routing_broker),
            event_repository=TradingEventRepository(session_factory=get_session_factory()),
            settings=settings,
            monitoring_service=get_monitoring_service(),
        ),
        settings=settings,
    )


@asynccontextmanager
async def lifespan_dependency() -> AsyncGenerator[None, None]:
    engine = get_engine()
    await init_db(engine)
    runtime = get_scheduler_runtime()
    await runtime.start()
    try:
        yield
    finally:
        await runtime.shutdown()

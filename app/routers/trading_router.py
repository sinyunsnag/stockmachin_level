from fastapi import APIRouter, Depends

from app.core.deps import (
    get_broker,
    get_order_execution_service,
    get_portfolio_service,
    get_scheduler_runtime,
    get_scheduler_service,
    get_strategy_engine_service,
    get_settings,
    get_monitoring_service,
    get_trading_event_repository,
)
from app.core.config import AppSettings
from app.models.strategy import StrategyRunRequest
from app.models.trading import (
    EmergencyStopRequest,
    MonitoringStatusResponse,
    OrdersListResponse,
    OrdersPreviewRequest,
    OrdersPreviewResponse,
    OrderAmendRequest,
    OrderCancelRequest,
    OrderResponse,
    PortfolioSnapshot,
    RunOnceRequest,
    RunOnceResponse,
    SchedulerJobInfo,
    SchedulerRunInfo,
    SchedulerStatusResponse,
)
from app.services.order_execution_service import OrderExecutionService
from app.services.portfolio_service import PortfolioService
from app.services.monitoring_service import MonitoringService
from app.services.scheduler_runtime_service import SchedulerRuntimeService
from app.services.scheduler_service import SchedulerService
from app.services.strategy_engine_service import StrategyEngineService
from app.services.brokers.base import BrokerProtocol
from app.db.repositories.trading_event_repository import TradingEventRepository

router = APIRouter(prefix="/trading", tags=["trading"])


@router.post("/run-once", response_model=RunOnceResponse)
async def run_once(
    request: RunOnceRequest,
    scheduler_service: SchedulerService = Depends(get_scheduler_service),
) -> RunOnceResponse:
    return await scheduler_service.run_once(request, job_name="MANUAL_API")


@router.post("/orders/preview", response_model=OrdersPreviewResponse)
async def preview_orders(
    request: OrdersPreviewRequest,
    strategy_service: StrategyEngineService = Depends(get_strategy_engine_service),
    execution_service: OrderExecutionService = Depends(get_order_execution_service),
) -> OrdersPreviewResponse:
    strategy_result = await strategy_service.run(
        StrategyRunRequest(
            market=request.market,
            horizon=request.horizon,
            symbols=request.symbols,
        )
    )
    orders = execution_service.build_orders_from_signals(strategy_result)
    return OrdersPreviewResponse(
        market=request.market,
        horizon=request.horizon,
        proposed_orders=orders,
    )


@router.get("/positions", response_model=PortfolioSnapshot)
async def get_positions(
    portfolio_service: PortfolioService = Depends(get_portfolio_service),
) -> PortfolioSnapshot:
    return await portfolio_service.get_snapshot()


@router.get("/orders", response_model=OrdersListResponse)
async def get_orders() -> OrdersListResponse:
    return OrdersListResponse(orders=[])


@router.post("/orders/amend", response_model=OrderResponse)
async def amend_order(
    request: OrderAmendRequest,
    broker: BrokerProtocol = Depends(get_broker),
    trading_event_repository: TradingEventRepository = Depends(get_trading_event_repository),
) -> OrderResponse:
    response = await broker.amend_order(request)
    await trading_event_repository.save_single_order_event(
        response=response,
        idempotency_key=f"amend-{request.order_id}",
        event_type="AMEND",
    )
    return response


@router.post("/orders/cancel", response_model=OrderResponse)
async def cancel_order(
    request: OrderCancelRequest,
    broker: BrokerProtocol = Depends(get_broker),
    trading_event_repository: TradingEventRepository = Depends(get_trading_event_repository),
) -> OrderResponse:
    response = await broker.cancel_order(request)
    await trading_event_repository.save_single_order_event(
        response=response,
        idempotency_key=f"cancel-{request.order_id}",
        event_type="CANCEL",
    )
    return response


@router.get("/scheduler/status", response_model=SchedulerStatusResponse)
async def get_scheduler_status(
    runtime: SchedulerRuntimeService = Depends(get_scheduler_runtime),
    scheduler_service: SchedulerService = Depends(get_scheduler_service),
) -> SchedulerStatusResponse:
    jobs = [SchedulerJobInfo(**job) for job in runtime.list_jobs()]
    recent_runs_raw = await scheduler_service.list_recent_runs(limit=20)
    recent_runs = [SchedulerRunInfo(**row) for row in recent_runs_raw]
    return SchedulerStatusResponse(running=runtime.is_running(), jobs=jobs, recent_runs=recent_runs)


@router.post("/scheduler/trigger/{job_id}", response_model=SchedulerStatusResponse)
async def trigger_scheduler_job(
    job_id: str,
    runtime: SchedulerRuntimeService = Depends(get_scheduler_runtime),
    scheduler_service: SchedulerService = Depends(get_scheduler_service),
) -> SchedulerStatusResponse:
    await runtime.trigger_job(job_id)
    jobs = [SchedulerJobInfo(**job) for job in runtime.list_jobs()]
    recent_runs_raw = await scheduler_service.list_recent_runs(limit=20)
    recent_runs = [SchedulerRunInfo(**row) for row in recent_runs_raw]
    return SchedulerStatusResponse(running=runtime.is_running(), jobs=jobs, recent_runs=recent_runs)


@router.get("/monitoring/status", response_model=MonitoringStatusResponse)
async def get_monitoring_status(
    monitoring_service: MonitoringService = Depends(get_monitoring_service),
    settings: AppSettings = Depends(get_settings),
) -> MonitoringStatusResponse:
    snapshot = monitoring_service.snapshot()
    return MonitoringStatusResponse(
        live_trading_enabled=settings.live_trading_enabled,
        **snapshot,
    )


@router.post("/monitoring/emergency-stop", response_model=MonitoringStatusResponse)
async def set_emergency_stop(
    request: EmergencyStopRequest,
    monitoring_service: MonitoringService = Depends(get_monitoring_service),
    settings: AppSettings = Depends(get_settings),
) -> MonitoringStatusResponse:
    monitoring_service.set_emergency_stop(request.enabled)
    snapshot = monitoring_service.snapshot()
    return MonitoringStatusResponse(
        live_trading_enabled=settings.live_trading_enabled,
        **snapshot,
    )


def get_router() -> APIRouter:
    return router

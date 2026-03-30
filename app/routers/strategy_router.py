from fastapi import APIRouter, Depends

from app.core.deps import get_strategy_engine_service
from app.models.strategy import BacktestRequest, BacktestResponse
from app.services.strategy_engine_service import StrategyEngineService

router = APIRouter(prefix="/strategy", tags=["strategy"])


@router.post("/backtest", response_model=BacktestResponse)
async def backtest_strategy(
    request: BacktestRequest,
    service: StrategyEngineService = Depends(get_strategy_engine_service),
) -> BacktestResponse:
    return await service.backtest(request)


def get_router() -> APIRouter:
    return router

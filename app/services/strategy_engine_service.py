from app.core.config import AppSettings
from app.models.market import MarketDataRequest
from app.models.strategy import (
    BacktestRequest,
    BacktestResponse,
    BacktestResultItem,
    StrategyRunRequest,
    StrategyRunResponse,
)
from app.services.market_data_service import MarketDataService
from app.services.strategies.base import StrategyRegistry


class StrategyEngineService:
    def __init__(
        self,
        market_data_service: MarketDataService,
        settings: AppSettings,
        strategy_registry: StrategyRegistry,
    ):
        self._market_data_service = market_data_service
        self._settings = settings
        self._strategy_registry = strategy_registry

    async def run(self, request: StrategyRunRequest) -> StrategyRunResponse:
        strategy = self._strategy_registry.get(request.market, request.horizon)
        signals = []
        for symbol in request.symbols:
            market_data = await self._market_data_service.get_bars(
                MarketDataRequest(symbol=symbol, market=request.market, lookback=130)
            )
            prices = [bar.close for bar in market_data.bars]
            signal = strategy.generate_signal(symbol=symbol, prices=prices, settings=self._settings)
            signals.append(signal)

        return StrategyRunResponse(market=request.market, horizon=request.horizon, signals=signals)

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        results: list[BacktestResultItem] = []
        for symbol in request.symbols:
            run_result = await self.run(
                StrategyRunRequest(
                    market=request.market,
                    horizon=request.horizon,
                    symbols=[symbol],
                )
            )
            signal = run_result.signals[0]
            simulated_return = max(min(signal.score, 0.3), -0.2)
            results.append(
                BacktestResultItem(
                    symbol=symbol,
                    total_return_ratio=simulated_return,
                    max_drawdown_ratio=min(simulated_return * -0.5, 0.2),
                    win_rate_ratio=0.55 if simulated_return > 0 else 0.45,
                )
            )

        return BacktestResponse(market=request.market, horizon=request.horizon, results=results)

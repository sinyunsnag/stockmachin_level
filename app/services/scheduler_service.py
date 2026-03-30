import asyncio
from datetime import UTC, datetime

from app.core.config import AppSettings
from app.db.repositories.trading_event_repository import TradingEventRepository
from app.models.enums import HorizonType, MarketType
from app.models.market import MarketDataRequest
from app.models.strategy import StrategyRunRequest
from app.models.trading import RunOnceRequest, RunOnceResponse
from app.services.market_data_service import MarketDataService
from app.services.monitoring_service import MonitoringService
from app.services.order_execution_service import OrderExecutionService
from app.services.portfolio_service import PortfolioService
from app.services.strategy_engine_service import StrategyEngineService


DEFAULT_SYMBOLS: dict[MarketType, list[str]] = {
    MarketType.KR_STOCK: ["005930", "000660"],
    MarketType.US_STOCK: ["AAPL", "MSFT"],
    MarketType.COIN: ["KRW-BTC", "KRW-ETH"],
}


class SchedulerService:
    def __init__(
        self,
        strategy_engine: StrategyEngineService,
        market_data_service: MarketDataService,
        order_execution: OrderExecutionService,
        portfolio_service: PortfolioService,
        event_repository: TradingEventRepository,
        settings: AppSettings,
        monitoring_service: MonitoringService,
    ):
        self._strategy_engine = strategy_engine
        self._market_data_service = market_data_service
        self._order_execution = order_execution
        self._portfolio_service = portfolio_service
        self._event_repository = event_repository
        self._settings = settings
        self._monitoring_service = monitoring_service
        self._run_lock = asyncio.Lock()

    async def run_once(self, request: RunOnceRequest, job_name: str = "manual") -> RunOnceResponse:
        if self._run_lock.locked():
            raise RuntimeError("A trading run is already in progress.")
        if self._monitoring_service.is_emergency_stop_enabled() and not request.dry_run:
            raise RuntimeError("Emergency stop is enabled. Live run is blocked.")
        if not self._settings.kis_mock_enabled and not self._settings.live_trading_enabled and not request.dry_run:
            raise RuntimeError("Live trading is disabled by configuration.")

        async with self._run_lock:
            return await self._run_once_internal(request=request, job_name=job_name)

    async def _run_once_internal(self, request: RunOnceRequest, job_name: str = "manual") -> RunOnceResponse:
        started_at = datetime.now(UTC)
        run_id = await self._event_repository.create_scheduler_run(job_name)
        self._monitoring_service.mark_run_started()
        markets = request.markets or [MarketType.KR_STOCK, MarketType.US_STOCK]
        horizons = request.horizons or [HorizonType.SHORT_TERM, HorizonType.LONG_TERM]

        if not self._settings.coin_enabled and MarketType.COIN in markets:
            markets = [market for market in markets if market != MarketType.COIN]

        portfolio = await self._portfolio_service.get_snapshot()
        all_orders = []
        signal_count = 0

        try:
            for market in markets:
                symbols = DEFAULT_SYMBOLS.get(market, [])
                if not symbols:
                    continue
                symbols = await self._select_rising_symbols(market=market, symbols=symbols)
                if not symbols:
                    continue

                for horizon in horizons:
                    if market == MarketType.COIN and horizon == HorizonType.LONG_TERM:
                        continue
                    strategy_result = await self._strategy_engine.run(
                        StrategyRunRequest(
                            market=market,
                            horizon=horizon,
                            symbols=symbols,
                        )
                    )
                    signal_count += len(strategy_result.signals)
                    await self._event_repository.save_signals(strategy_result.signals)
                    last_price_map = await self._build_last_price_map(market=market, symbols=symbols)
                    orders = self._order_execution.build_orders_from_signals(
                        strategy_result,
                        portfolio=portfolio,
                        last_price_map=last_price_map,
                    )
                    if not orders:
                        continue

                    order_results = await self._order_execution.execute_orders(
                        orders=orders,
                        portfolio=portfolio,
                        last_price_map=last_price_map,
                        dry_run=request.dry_run,
                    )
                    await self._event_repository.save_orders(orders, order_results)
                    all_orders.extend(order_results)

            latest_snapshot = await self._portfolio_service.get_snapshot()
            await self._event_repository.save_position_snapshot(latest_snapshot)
            await self._event_repository.finish_scheduler_run(run_id, status="SUCCESS")
            rejected_count = sum(1 for order in all_orders if order.status == "REJECTED")
            self._monitoring_service.add_execution_counters(
                signal_count=signal_count,
                order_count=len(all_orders),
                rejected_order_count=rejected_count,
            )
            self._monitoring_service.mark_run_finished(success=True)
        except Exception as exc:
            await self._event_repository.finish_scheduler_run(
                run_id,
                status="FAILED",
                error_message=str(exc),
            )
            self._monitoring_service.mark_run_finished(success=False, error_message=str(exc))
            raise

        finished_at = datetime.now(UTC)
        return RunOnceResponse(
            started_at=started_at,
            finished_at=finished_at,
            dry_run=request.dry_run,
            signal_count=signal_count,
            order_count=len(all_orders),
            orders=all_orders,
        )

    async def list_recent_runs(self, limit: int = 20) -> list[dict]:
        return await self._event_repository.list_recent_scheduler_runs(limit=limit)

    async def _select_rising_symbols(self, market: MarketType, symbols: list[str]) -> list[str]:
        if not self._settings.market_regime.enabled:
            return symbols

        lookback = self._settings.market_regime.lookback_days
        candidates: list[tuple[str, float]] = []
        positive_count = 0
        total_count = 0
        sum_returns = 0.0

        for symbol in symbols:
            market_data = await self._market_data_service.get_bars(
                MarketDataRequest(symbol=symbol, market=market, lookback=max(lookback + 1, 30))
            )
            closes = [bar.close for bar in market_data.bars]
            if len(closes) < 2:
                continue

            idx = max(0, len(closes) - 1 - lookback)
            base = closes[idx]
            if base <= 0:
                continue
            current = closes[-1]
            ret = (current - base) / base

            total_count += 1
            sum_returns += ret
            if ret > 0:
                positive_count += 1
            if ret >= self._settings.market_regime.min_symbol_return_ratio:
                candidates.append((symbol, ret))

        if total_count == 0:
            return []

        breadth_ratio = positive_count / total_count
        avg_return_ratio = sum_returns / total_count
        if breadth_ratio < self._settings.market_regime.min_breadth_ratio:
            return []
        if avg_return_ratio < self._settings.market_regime.min_avg_return_ratio:
            return []
        if not candidates:
            return []

        candidates.sort(key=lambda item: item[1], reverse=True)
        top_n = self._settings.market_regime.top_symbols_per_market
        return [symbol for symbol, _ in candidates[:top_n]]

    async def _build_last_price_map(self, market: MarketType, symbols: list[str]) -> dict[str, float]:
        price_map: dict[str, float] = {}
        for symbol in symbols:
            market_data = await self._market_data_service.get_bars(
                MarketDataRequest(symbol=symbol, market=market, lookback=30)
            )
            closes = [bar.close for bar in market_data.bars]
            price_map[symbol] = closes[-1] if closes else 0.0
        return price_map

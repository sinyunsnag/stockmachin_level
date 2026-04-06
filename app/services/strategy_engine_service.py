from app.core.config import AppSettings
from app.models.enums import MarketType, SignalAction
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
        lookback = 130
        if request.market == MarketType.COIN:
            lookback = max(lookback, self._settings.coin_swing.backtest_lookback_bars)
        for symbol in request.symbols:
            market_data = await self._market_data_service.get_bars(
                MarketDataRequest(symbol=symbol, market=request.market, lookback=lookback)
            )
            prices = [bar.close for bar in market_data.bars]
            signal = strategy.generate_signal(
                symbol=symbol,
                prices=prices,
                settings=self._settings,
                bars=market_data.bars,
            )
            signals.append(signal)

        return StrategyRunResponse(market=request.market, horizon=request.horizon, signals=signals)

    async def backtest(self, request: BacktestRequest) -> BacktestResponse:
        results: list[BacktestResultItem] = []
        lookback = 260 if request.market == MarketType.COIN else 180
        for symbol in request.symbols:
            strategy = self._strategy_registry.get(request.market, request.horizon)
            market_data = await self._market_data_service.get_bars(
                MarketDataRequest(symbol=symbol, market=request.market, lookback=lookback)
            )
            bars = market_data.bars
            closes = [bar.close for bar in bars]
            if len(closes) < 80:
                results.append(
                    BacktestResultItem(
                        symbol=symbol,
                        total_return_ratio=0.0,
                        max_drawdown_ratio=0.0,
                        win_rate_ratio=0.0,
                    )
                )
                continue

            equity = 1.0
            peak_equity = 1.0
            max_drawdown = 0.0
            in_position = False
            entry_price = 0.0
            trades: list[float] = []
            warmup = 70
            for idx in range(warmup, len(bars)):
                partial_bars = bars[: idx + 1]
                partial_closes = closes[: idx + 1]
                signal = strategy.generate_signal(
                    symbol=symbol,
                    prices=partial_closes,
                    settings=self._settings,
                    bars=partial_bars,
                )
                price = partial_closes[-1]
                if signal.action == SignalAction.ENTER and not in_position and price > 0:
                    in_position = True
                    entry_price = price
                    continue

                if signal.action == SignalAction.EXIT and in_position and entry_price > 0:
                    trade_return = (price - entry_price) / entry_price
                    if request.market == MarketType.COIN:
                        trade_return -= (self._settings.coin_taker_fee_ratio + self._settings.coin_slippage_ratio) * 2
                    trades.append(trade_return)
                    equity *= 1 + trade_return
                    in_position = False
                    peak_equity = max(peak_equity, equity)
                    if peak_equity > 0:
                        max_drawdown = max(max_drawdown, (peak_equity - equity) / peak_equity)

            if in_position and entry_price > 0:
                final_return = (closes[-1] - entry_price) / entry_price
                if request.market == MarketType.COIN:
                    final_return -= (self._settings.coin_taker_fee_ratio + self._settings.coin_slippage_ratio) * 2
                trades.append(final_return)
                equity *= 1 + final_return

            trade_count = len(trades)
            win_count = len([item for item in trades if item > 0])
            win_rate = win_count / trade_count if trade_count > 0 else 0.0
            avg_r = (
                sum(item / max(self._settings.risk.stop_loss_ratio, 1e-6) for item in trades) / trade_count
                if trade_count > 0
                else 0.0
            )
            expectancy = (
                win_rate * avg_r
                - (1 - win_rate) * abs(min(avg_r, 0.0))
                if trade_count > 0
                else 0.0
            )
            bars_per_week = 42 if request.market == MarketType.COIN else 5
            span_weeks = max(len(bars) / bars_per_week, 1.0)
            trades_per_week = trade_count / span_weeks
            recommended_freq = "1-3"
            if trades_per_week > 7:
                recommended_freq = "3-7"
            elif trades_per_week > 3:
                recommended_freq = "3-7"
            elif trades_per_week > 1:
                recommended_freq = "1-3"

            results.append(
                BacktestResultItem(
                    symbol=symbol,
                    total_return_ratio=equity - 1,
                    max_drawdown_ratio=max_drawdown,
                    win_rate_ratio=win_rate,
                    trade_count=trade_count,
                    avg_r_multiple=avg_r,
                    expectancy_ratio=expectancy,
                    recommended_trades_per_week=recommended_freq,
                )
            )

        return BacktestResponse(market=request.market, horizon=request.horizon, results=results)

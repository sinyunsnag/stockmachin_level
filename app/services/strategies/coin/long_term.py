from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.market import PriceBar
from app.models.strategy import StrategySignal
from app.utils.indicators import moving_average, volatility


class CoinLongTermStrategy:
    market = MarketType.COIN
    horizon = HorizonType.LONG_TERM

    def generate_signal(
        self,
        symbol: str,
        prices: list[float],
        settings: AppSettings,
        bars: list[PriceBar] | None = None,
    ) -> StrategySignal:
        if not settings.coin_enabled:
            return StrategySignal(
                strategy_key="COIN_LONG_TERM_DISABLED",
                symbol=symbol,
                market=self.market,
                horizon=self.horizon,
                action=SignalAction.HOLD,
                score=0.0,
                reason="Coin trading disabled",
            )

        trend_ma = moving_average(prices, settings.long_term.trend_window)
        current = prices[-1] if prices else 0.0
        vol = volatility(prices[-20:]) if len(prices) >= 20 else volatility(prices)
        score = 0.0 if vol == 0 else (current - trend_ma) / vol

        action = SignalAction.ENTER if current > trend_ma else SignalAction.EXIT
        return StrategySignal(
            strategy_key="COIN_LONG_TERM_TREND",
            symbol=symbol,
            market=self.market,
            horizon=self.horizon,
            action=action,
            score=score,
            reason="Coin long-term strategy",
        )

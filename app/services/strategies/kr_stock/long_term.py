from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.market import PriceBar
from app.models.strategy import StrategySignal
from app.utils.indicators import moving_average, volatility


class KrLongTermStrategy:
    market = MarketType.KR_STOCK
    horizon = HorizonType.LONG_TERM

    def generate_signal(
        self,
        symbol: str,
        prices: list[float],
        settings: AppSettings,
        bars: list[PriceBar] | None = None,
    ) -> StrategySignal:
        trend_ma = moving_average(prices, settings.long_term.trend_window)
        current = prices[-1] if prices else 0.0
        vol = volatility(prices[-20:]) if len(prices) >= 20 else volatility(prices)
        score = 0.0 if vol == 0 else (current - trend_ma) / vol

        if current > trend_ma:
            action = SignalAction.ENTER
            reason = "KR long-term trend up"
        elif current < trend_ma:
            action = SignalAction.EXIT
            reason = "KR long-term trend down"
        else:
            action = SignalAction.HOLD
            reason = "KR long-term neutral"

        return StrategySignal(
            strategy_key="KR_LONG_TERM_TREND",
            symbol=symbol,
            market=self.market,
            horizon=self.horizon,
            action=action,
            score=score,
            reason=reason,
        )

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.market import PriceBar
from app.models.strategy import StrategySignal
from app.utils.indicators import momentum, moving_average


class KrShortTermStrategy:
    market = MarketType.KR_STOCK
    horizon = HorizonType.SHORT_TERM

    def generate_signal(
        self,
        symbol: str,
        prices: list[float],
        settings: AppSettings,
        bars: list[PriceBar] | None = None,
    ) -> StrategySignal:
        short_ma = moving_average(prices, settings.short_term.short_ma_window)
        long_ma = moving_average(prices, settings.short_term.long_ma_window)
        mom = momentum(prices, settings.short_term.momentum_window)

        action = SignalAction.HOLD
        reason = "KR short-term neutral"
        if short_ma > long_ma and mom > settings.short_term.momentum_threshold:
            action = SignalAction.ENTER
            reason = "KR momentum enter"
        elif short_ma < long_ma:
            action = SignalAction.EXIT
            reason = "KR trend broken"

        return StrategySignal(
            strategy_key="KR_SHORT_TERM_MOMENTUM",
            symbol=symbol,
            market=self.market,
            horizon=self.horizon,
            action=action,
            score=mom,
            reason=reason,
        )

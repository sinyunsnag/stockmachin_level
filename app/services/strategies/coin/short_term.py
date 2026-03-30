from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.strategy import StrategySignal
from app.utils.indicators import momentum, moving_average


class CoinShortTermStrategy:
    market = MarketType.COIN
    horizon = HorizonType.SHORT_TERM

    def generate_signal(self, symbol: str, prices: list[float], settings: AppSettings) -> StrategySignal:
        if not settings.coin_enabled:
            return StrategySignal(
                strategy_key="COIN_SHORT_TERM_DISABLED",
                symbol=symbol,
                market=self.market,
                horizon=self.horizon,
                action=SignalAction.HOLD,
                score=0.0,
                reason="Coin trading disabled",
            )

        short_ma = moving_average(prices, settings.short_term.short_ma_window)
        long_ma = moving_average(prices, settings.short_term.long_ma_window)
        mom = momentum(prices, settings.short_term.momentum_window)

        action = SignalAction.HOLD
        reason = "Coin short-term hold"
        if short_ma > long_ma and mom > settings.short_term.momentum_threshold:
            action = SignalAction.ENTER
            reason = "Coin short-term momentum enter"
        elif short_ma < long_ma or mom < 0:
            action = SignalAction.EXIT
            reason = "Coin short-term exit by trend/momentum"

        return StrategySignal(
            strategy_key="COIN_SHORT_TERM_MOMENTUM",
            symbol=symbol,
            market=self.market,
            horizon=self.horizon,
            action=action,
            score=mom,
            reason=reason,
        )

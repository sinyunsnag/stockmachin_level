from datetime import datetime

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, SignalAction
from app.models.market import PriceBar
from app.models.strategy import StrategySignal
from app.utils.indicators import average, average_true_range, exponential_moving_average


class CoinShortTermStrategy:
    market = MarketType.COIN
    horizon = HorizonType.SHORT_TERM
    _last_exit_time_by_symbol: dict[str, datetime] = {}

    def generate_signal(
        self,
        symbol: str,
        prices: list[float],
        settings: AppSettings,
        bars: list[PriceBar] | None = None,
    ) -> StrategySignal:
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
        if not settings.coin_swing.enabled:
            return StrategySignal(
                strategy_key="COIN_SHORT_TERM_SWING_DISABLED",
                symbol=symbol,
                market=self.market,
                horizon=self.horizon,
                action=SignalAction.HOLD,
                score=0.0,
                reason="Coin swing strategy disabled",
            )
        if not bars:
            return StrategySignal(
                strategy_key="COIN_SHORT_TERM_NO_BARS",
                symbol=symbol,
                market=self.market,
                horizon=self.horizon,
                action=SignalAction.HOLD,
                score=0.0,
                reason="Missing bars for swing strategy",
            )

        closes = [bar.close for bar in bars]
        highs = [bar.high for bar in bars]
        lows = [bar.low for bar in bars]
        volumes = [bar.volume for bar in bars]
        current = closes[-1]

        intraday_ema = exponential_moving_average(closes, settings.coin_swing.intraday_ema_window)
        atr = average_true_range(
            highs=highs,
            lows=lows,
            closes=closes,
            window=settings.coin_swing.atr_window,
        )
        avg_volume = average(volumes, settings.coin_swing.volume_window)
        if intraday_ema == 0 or atr == 0 or avg_volume == 0:
            return StrategySignal(
                strategy_key="COIN_SHORT_TERM_SWING",
                symbol=symbol,
                market=self.market,
                horizon=self.horizon,
                action=SignalAction.HOLD,
                score=0.0,
                reason="Insufficient bars for EMA/ATR/volume",
            )

        bars_per_day = max(1, settings.coin_swing.bars_per_day)
        daily_closes = closes[::bars_per_day]
        trend_fast = exponential_moving_average(daily_closes, settings.coin_swing.trend_ema_fast_window)
        trend_slow = exponential_moving_average(daily_closes, settings.coin_swing.trend_ema_slow_window)
        trend_ok = trend_fast > trend_slow and current > trend_fast > 0

        prev_high = highs[-2] if len(highs) >= 2 else highs[-1]
        breakout_ok = current > prev_high
        pullback_ok = abs(current - intraday_ema) <= atr * settings.coin_swing.pullback_atr_multiple
        volume_ratio = volumes[-1] / avg_volume if avg_volume > 0 else 0.0
        volume_ok = volume_ratio >= settings.coin_swing.min_volume_ratio
        volatility_score = min(1.0, max(0.0, atr / current * 100 / 3.0)) if current > 0 else 0.0
        structure_ok = current > intraday_ema

        setup_score = (
            (1.0 if trend_ok else 0.0) * 0.4
            + (1.0 if volume_ok else 0.0) * 0.2
            + volatility_score * 0.2
            + (1.0 if breakout_ok and structure_ok else 0.0) * 0.2
        )

        fee_ratio = settings.coin_taker_fee_ratio * 2 + settings.coin_slippage_ratio * 2
        expected_return_ratio = (
            settings.coin_swing.assumed_risk_reward_ratio * settings.coin_swing.atr_stop_multiple * atr / current
            if current > 0
            else 0.0
        )
        fee_ok = expected_return_ratio >= fee_ratio * settings.coin_swing.min_expected_to_fee_multiple

        action = SignalAction.HOLD
        reason = "Coin swing hold"
        timestamp = bars[-1].timestamp
        cooldown_ok = True
        if symbol in self._last_exit_time_by_symbol:
            elapsed_seconds = (timestamp - self._last_exit_time_by_symbol[symbol]).total_seconds()
            cooldown_seconds = settings.coin_swing.reentry_cooldown_bars * 4 * 3600
            cooldown_ok = elapsed_seconds >= cooldown_seconds

        if current < intraday_ema:
            action = SignalAction.EXIT
            self._last_exit_time_by_symbol[symbol] = timestamp
            reason = "Exit: close below 4H EMA20 trail"
        elif (
            trend_ok
            and breakout_ok
            and pullback_ok
            and volume_ok
            and fee_ok
            and cooldown_ok
            and setup_score >= settings.coin_swing.min_setup_score
        ):
            action = SignalAction.ENTER
            reason = "Enter: trend+pullback breakout with A+ setup"
        elif not fee_ok:
            reason = "Hold: expected return is too low vs fee/slippage"
        elif not cooldown_ok:
            reason = "Hold: re-entry cooldown active"
        else:
            reason = "Hold: setup score below threshold"

        return StrategySignal(
            strategy_key="COIN_SHORT_TERM_SWING",
            symbol=symbol,
            market=self.market,
            horizon=self.horizon,
            action=action,
            score=setup_score,
            reason=reason,
        )

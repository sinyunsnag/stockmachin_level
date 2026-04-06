from app.core.config import RiskConfig
from app.models.enums import OrderSide
from app.models.trading import OrderRequest, PortfolioSnapshot


class RiskService:
    def __init__(self, config: RiskConfig):
        self._config = config
        self._seen_idempotency_keys: set[str] = set()

    def validate_order(self, order: OrderRequest, portfolio: PortfolioSnapshot, last_price: float) -> bool:
        if order.idempotency_key in self._seen_idempotency_keys:
            return False

        if portfolio.total_equity <= 0:
            return False

        notional = order.quote_amount if order.quote_amount and order.quote_amount > 0 else order.quantity * last_price
        if notional <= 0:
            return False
        if notional / portfolio.total_equity > self._config.max_order_notional_ratio:
            return False

        per_trade_cap = portfolio.total_equity * self._config.per_trade_risk_ratio * self._config.max_leverage
        if notional > per_trade_cap:
            return False

        if portfolio.daily_pnl_ratio <= -self._config.daily_loss_limit_ratio:
            return False

        if portfolio.weekly_pnl_ratio <= -self._config.weekly_loss_limit_ratio:
            return False

        if order.side == OrderSide.BUY:
            unique_symbols = {position.symbol for position in portfolio.positions if position.quantity > 0}
            if order.symbol not in unique_symbols and len(unique_symbols) >= self._config.max_concurrent_positions:
                return False

        current_exposure = sum(position.quantity * position.current_price for position in portfolio.positions)
        if (current_exposure + notional) / portfolio.total_equity > self._config.max_leverage:
            return False

        return True

    def mark_idempotency_key(self, key: str) -> None:
        self._seen_idempotency_keys.add(key)

from app.core.config import RiskConfig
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
        if notional / portfolio.total_equity > self._config.max_order_notional_ratio:
            return False

        if portfolio.daily_pnl_ratio <= -self._config.daily_loss_limit_ratio:
            return False

        return True

    def mark_idempotency_key(self, key: str) -> None:
        self._seen_idempotency_keys.add(key)

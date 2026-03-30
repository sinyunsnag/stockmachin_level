from datetime import UTC, datetime
from uuid import uuid4

from app.core.config import AppSettings
from app.models.enums import MarketType, OrderSide, SignalAction
from app.models.strategy import StrategyRunResponse
from app.models.trading import OrderRequest, OrderResponse, PortfolioSnapshot
from app.services.brokers.base import BrokerProtocol
from app.services.risk_service import RiskService


class OrderExecutionService:
    def __init__(self, broker: BrokerProtocol, risk_service: RiskService, settings: AppSettings):
        self._broker = broker
        self._risk_service = risk_service
        self._settings = settings

    def build_orders_from_signals(
        self,
        strategy_response: StrategyRunResponse,
        quantity: int = 1,
        portfolio: PortfolioSnapshot | None = None,
        last_price_map: dict[str, float] | None = None,
    ) -> list[OrderRequest]:
        orders: list[OrderRequest] = []
        for signal in strategy_response.signals:
            if signal.action == SignalAction.HOLD:
                continue

            side = OrderSide.BUY if signal.action == SignalAction.ENTER else OrderSide.SELL
            quantity = float(quantity)
            quote_amount: float | None = None

            if signal.market == MarketType.COIN:
                if side == OrderSide.BUY:
                    if self._settings.coin_buy_policy == "KRW_AMOUNT":
                        quote_amount = self._settings.coin_buy_krw_amount
                        quantity = 0.0
                    else:
                        quantity = self._settings.coin_buy_volume
                else:
                    quantity = self._settings.coin_sell_volume
            else:
                if portfolio and last_price_map:
                    price = last_price_map.get(signal.symbol, 0.0)
                    if side == OrderSide.BUY:
                        target_notional = portfolio.total_equity * self._settings.stock_order_notional_ratio
                        if price > 0:
                            quantity = float(max(1, int(target_notional / price)))
                    else:
                        holding_qty = sum(
                            position.quantity
                            for position in portfolio.positions
                            if position.market == signal.market and position.symbol == signal.symbol
                        )
                        quantity = float(int(holding_qty))
                        if quantity <= 0:
                            continue

            orders.append(
                OrderRequest(
                    symbol=signal.symbol,
                    market=signal.market,
                    horizon=signal.horizon,
                    side=side,
                    quantity=quantity,
                    quote_amount=quote_amount,
                    idempotency_key=f"{signal.strategy_key}-{signal.symbol}-{uuid4().hex[:8]}",
                )
            )
        return orders

    async def execute_orders(
        self,
        orders: list[OrderRequest],
        portfolio: PortfolioSnapshot,
        last_price_map: dict[str, float],
        dry_run: bool,
    ) -> list[OrderResponse]:
        responses: list[OrderResponse] = []
        for order in orders:
            price = last_price_map.get(order.symbol, 0.0)
            if not self._risk_service.validate_order(order, portfolio, price):
                responses.append(
                    OrderResponse(
                        order_id=f"REJECT-{uuid4().hex[:8]}",
                        symbol=order.symbol,
                        market=order.market,
                        side=order.side,
                        quantity=order.quantity,
                        status="REJECTED",
                        message="risk guard blocked",
                    )
                )
                continue

            self._risk_service.mark_idempotency_key(order.idempotency_key)

            if dry_run:
                responses.append(
                    OrderResponse(
                        order_id=f"DRY-{uuid4().hex[:8]}",
                        symbol=order.symbol,
                        market=order.market,
                        side=order.side,
                        quantity=order.quantity,
                        status="PREVIEW",
                        message=f"generated at {datetime.now(UTC).isoformat()}",
                    )
                )
                continue

            responses.append(await self._broker.place_order(order))
        return responses

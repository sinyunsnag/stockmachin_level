from app.models.enums import MarketType
from app.models.market import MarketDataRequest, MarketDataResponse
from app.models.trading import (
    OrderAmendRequest,
    OrderCancelRequest,
    OrderRequest,
    OrderResponse,
    PortfolioSnapshot,
)
from app.services.brokers.base import BrokerProtocol


class RoutingBrokerAdapter:
    def __init__(self, stock_broker: BrokerProtocol, coin_broker: BrokerProtocol):
        self._stock_broker = stock_broker
        self._coin_broker = coin_broker

    def _broker_for_market(self, market: MarketType) -> BrokerProtocol:
        if market == MarketType.COIN:
            return self._coin_broker
        return self._stock_broker

    async def get_market_data(self, request: MarketDataRequest) -> MarketDataResponse:
        return await self._broker_for_market(request.market).get_market_data(request)

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        return await self._broker_for_market(request.market).place_order(request)

    async def amend_order(self, request: OrderAmendRequest) -> OrderResponse:
        return await self._broker_for_market(request.market).amend_order(request)

    async def cancel_order(self, request: OrderCancelRequest) -> OrderResponse:
        return await self._broker_for_market(request.market).cancel_order(request)

    async def get_portfolio(self) -> PortfolioSnapshot:
        return await self._stock_broker.get_portfolio()

from typing import Protocol

from app.models.market import MarketDataRequest, MarketDataResponse
from app.models.trading import (
    OrderAmendRequest,
    OrderCancelRequest,
    OrderRequest,
    OrderResponse,
    PortfolioSnapshot,
)


class BrokerProtocol(Protocol):
    async def get_market_data(self, request: MarketDataRequest) -> MarketDataResponse:
        ...

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        ...

    async def amend_order(self, request: OrderAmendRequest) -> OrderResponse:
        ...

    async def cancel_order(self, request: OrderCancelRequest) -> OrderResponse:
        ...

    async def get_portfolio(self) -> PortfolioSnapshot:
        ...

from app.models.market import MarketDataRequest, MarketDataResponse
from app.services.brokers.base import BrokerProtocol


class MarketDataService:
    def __init__(self, broker: BrokerProtocol):
        self._broker = broker

    async def get_bars(self, request: MarketDataRequest) -> MarketDataResponse:
        return await self._broker.get_market_data(request)

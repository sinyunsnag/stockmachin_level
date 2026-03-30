from app.models.trading import PortfolioSnapshot
from app.services.brokers.base import BrokerProtocol


class PortfolioService:
    def __init__(self, broker: BrokerProtocol):
        self._broker = broker

    async def get_snapshot(self) -> PortfolioSnapshot:
        return await self._broker.get_portfolio()

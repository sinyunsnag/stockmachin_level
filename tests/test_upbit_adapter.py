import pytest

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, OrderSide
from app.models.market import MarketDataRequest
from app.models.trading import OrderRequest
from app.services.brokers.upbit_adapter import UpbitBrokerAdapter


@pytest.mark.asyncio
async def test_upbit_mock_market_data() -> None:
    adapter = UpbitBrokerAdapter(AppSettings(kis_mock_enabled=True))
    response = await adapter.get_market_data(
        MarketDataRequest(symbol="KRW-BTC", market=MarketType.COIN, lookback=30)
    )
    assert response.market == MarketType.COIN
    assert len(response.bars) >= 1


@pytest.mark.asyncio
async def test_upbit_mock_place_order() -> None:
    adapter = UpbitBrokerAdapter(AppSettings(kis_mock_enabled=True))
    response = await adapter.place_order(
        OrderRequest(
            symbol="KRW-BTC",
            market=MarketType.COIN,
            horizon=HorizonType.SHORT_TERM,
            side=OrderSide.BUY,
            quantity=1,
            idempotency_key="upbit-test",
        )
    )
    assert response.market == MarketType.COIN
    assert response.status == "FILLED"


@pytest.mark.asyncio
async def test_upbit_mock_place_order_with_quote_amount() -> None:
    adapter = UpbitBrokerAdapter(AppSettings(kis_mock_enabled=True))
    response = await adapter.place_order(
        OrderRequest(
            symbol="KRW-ETH",
            market=MarketType.COIN,
            horizon=HorizonType.SHORT_TERM,
            side=OrderSide.BUY,
            quantity=0,
            quote_amount=12000,
            idempotency_key="upbit-krw-buy",
        )
    )
    assert response.market == MarketType.COIN
    assert response.status == "FILLED"

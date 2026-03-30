import pytest

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType
from app.models.trading import OrderAmendRequest, OrderCancelRequest
from app.services.brokers.kis_adapter import KisBrokerAdapter


@pytest.mark.asyncio
async def test_kis_mock_amend_order() -> None:
    adapter = KisBrokerAdapter(AppSettings(kis_mock_enabled=True))
    response = await adapter.amend_order(
        OrderAmendRequest(
            market=MarketType.KR_STOCK,
            horizon=HorizonType.SHORT_TERM,
            order_id="MOCK-1",
            symbol="005930",
            quantity=1,
            price=71000,
        )
    )
    assert response.status == "AMENDED"
    assert response.order_id == "MOCK-1"


@pytest.mark.asyncio
async def test_kis_mock_cancel_order() -> None:
    adapter = KisBrokerAdapter(AppSettings(kis_mock_enabled=True))
    response = await adapter.cancel_order(
        OrderCancelRequest(
            market=MarketType.US_STOCK,
            horizon=HorizonType.LONG_TERM,
            order_id="MOCK-2",
            symbol="AAPL",
            quantity=1,
        )
    )
    assert response.status == "CANCELED"
    assert response.order_id == "MOCK-2"


def test_retryable_kis_error_detector() -> None:
    assert KisBrokerAdapter._is_retryable_kis_error({"msg_cd": "EGW00123"}) is True
    assert KisBrokerAdapter._is_retryable_kis_error({"msg1": "temporarily unavailable"}) is True
    assert KisBrokerAdapter._is_retryable_kis_error({"msg_cd": "NON_RETRY", "msg1": "invalid account"}) is False

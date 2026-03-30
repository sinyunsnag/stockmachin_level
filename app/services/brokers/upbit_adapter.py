from datetime import UTC, datetime
import hashlib
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import jwt

from app.core.config import AppSettings
from app.models.enums import MarketType, OrderSide
from app.models.market import MarketDataRequest, MarketDataResponse, PriceBar
from app.models.trading import OrderAmendRequest, OrderCancelRequest, OrderRequest, OrderResponse, PortfolioSnapshot


class UpbitBrokerAdapter:
    def __init__(self, settings: AppSettings):
        self._settings = settings

    def _auth_header(self, query_params: dict[str, str] | None = None) -> dict[str, str]:
        if not self._settings.upbit_access_key or not self._settings.upbit_secret_key:
            raise ValueError("Upbit API key/secret are required for live coin trading.")

        payload: dict[str, str] = {
            "access_key": self._settings.upbit_access_key,
            "nonce": str(uuid4()),
        }
        if query_params:
            query_string = urlencode(query_params).encode()
            payload["query_hash"] = hashlib.sha512(query_string).hexdigest()
            payload["query_hash_alg"] = "SHA512"

        token = jwt.encode(payload, self._settings.upbit_secret_key, algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}

    async def get_market_data(self, request: MarketDataRequest) -> MarketDataResponse:
        if request.market != MarketType.COIN:
            raise ValueError("Upbit adapter supports only COIN market.")

        if self._settings.kis_mock_enabled:
            now = datetime.now(UTC)
            bars = [
                PriceBar(
                    symbol=request.symbol,
                    market=request.market,
                    timestamp=now,
                    open=100000.0,
                    high=101000.0,
                    low=99000.0,
                    close=100500.0,
                    volume=10.0,
                )
            ]
            return MarketDataResponse(symbol=request.symbol, market=request.market, bars=bars)

        async with httpx.AsyncClient(base_url=self._settings.upbit_base_url, timeout=10.0) as client:
            response = await client.get(
                "/v1/candles/days",
                params={
                    "market": request.symbol,
                    "count": min(request.lookback, 200),
                },
            )
            response.raise_for_status()
            rows = response.json()

        bars = [
            PriceBar(
                symbol=request.symbol,
                market=request.market,
                timestamp=datetime.fromisoformat(row["candle_date_time_utc"]).replace(tzinfo=UTC),
                open=float(row["opening_price"]),
                high=float(row["high_price"]),
                low=float(row["low_price"]),
                close=float(row["trade_price"]),
                volume=float(row["candle_acc_trade_volume"]),
            )
            for row in reversed(rows)
        ]
        return MarketDataResponse(symbol=request.symbol, market=request.market, bars=bars)

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        if request.market != MarketType.COIN:
            raise ValueError("Upbit adapter supports only COIN market.")

        if self._settings.kis_mock_enabled:
            return OrderResponse(
                order_id=f"UPBIT-MOCK-{uuid4().hex[:10]}",
                symbol=request.symbol,
                market=request.market,
                side=request.side,
                quantity=request.quantity,
                status="FILLED",
                message="upbit mock filled",
            )

        side = "bid" if request.side == OrderSide.BUY else "ask"
        query_params: dict[str, str] = {
            "market": request.symbol,
            "side": side,
        }
        if request.side == OrderSide.BUY and request.quote_amount and request.quote_amount > 0:
            query_params["ord_type"] = "price"
            query_params["price"] = str(request.quote_amount)
        elif request.side == OrderSide.BUY and request.price is None:
            if request.quantity <= 0:
                raise ValueError("Coin buy volume must be greater than zero.")
            ticker_price = await self._get_ticker_price(request.symbol)
            query_params["ord_type"] = "limit"
            query_params["volume"] = str(request.quantity)
            query_params["price"] = str(ticker_price)
        elif request.side == OrderSide.SELL and request.price is None:
            if request.quantity <= 0:
                raise ValueError("Coin sell volume must be greater than zero.")
            query_params["ord_type"] = "market"
            query_params["volume"] = str(request.quantity)
        else:
            if request.quantity <= 0:
                raise ValueError("Coin order volume must be greater than zero.")
            query_params["ord_type"] = "limit"
            query_params["volume"] = str(request.quantity)
            query_params["price"] = str(request.price)

        async with httpx.AsyncClient(base_url=self._settings.upbit_base_url, timeout=10.0) as client:
            response = await client.post(
                "/v1/orders",
                params=query_params,
                headers=self._auth_header(query_params),
            )
            response.raise_for_status()
            payload = response.json()

        return OrderResponse(
            order_id=payload.get("uuid", f"UPBIT-{uuid4().hex[:10]}"),
            symbol=request.symbol,
            market=request.market,
            side=request.side,
            quantity=request.quantity,
            status="SENT",
            message=payload.get("state", ""),
        )

    async def _get_ticker_price(self, market_symbol: str) -> float:
        async with httpx.AsyncClient(base_url=self._settings.upbit_base_url, timeout=10.0) as client:
            response = await client.get("/v1/ticker", params={"markets": market_symbol})
            response.raise_for_status()
            rows = response.json()
            if not rows:
                raise ValueError("Upbit ticker response is empty.")
            return float(rows[0]["trade_price"])

    async def amend_order(self, request: OrderAmendRequest) -> OrderResponse:
        raise NotImplementedError("Upbit does not support direct amend. Cancel and place a new order.")

    async def cancel_order(self, request: OrderCancelRequest) -> OrderResponse:
        if request.market != MarketType.COIN:
            raise ValueError("Upbit adapter supports only COIN market.")

        if self._settings.kis_mock_enabled:
            return OrderResponse(
                order_id=request.order_id,
                symbol=request.symbol,
                market=request.market,
                side=OrderSide.SELL,
                quantity=request.quantity,
                status="CANCELED",
                message="upbit mock canceled",
            )

        query_params = {"uuid": request.order_id}
        async with httpx.AsyncClient(base_url=self._settings.upbit_base_url, timeout=10.0) as client:
            response = await client.delete(
                "/v1/order",
                params=query_params,
                headers=self._auth_header(query_params),
            )
            response.raise_for_status()
            payload = response.json()

        return OrderResponse(
            order_id=payload.get("uuid", request.order_id),
            symbol=request.symbol,
            market=request.market,
            side=OrderSide.SELL,
            quantity=request.quantity,
            status="CANCELED",
            message=payload.get("state", ""),
        )

    async def get_portfolio(self) -> PortfolioSnapshot:
        return PortfolioSnapshot(total_equity=0.0, daily_pnl_ratio=0.0, positions=[])

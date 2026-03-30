from datetime import UTC, datetime, timedelta
import asyncio
from typing import Any
from uuid import uuid4

import httpx

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType, OrderSide
from app.models.market import MarketDataRequest, MarketDataResponse, PriceBar
from app.models.trading import (
    OrderAmendRequest,
    OrderCancelRequest,
    OrderRequest,
    OrderResponse,
    PortfolioSnapshot,
)


class KisBrokerAdapter:
    def __init__(self, settings: AppSettings):
        self._settings = settings
        self._token: str = ""
        self._token_expires_at: datetime | None = None

    async def _ensure_token(self) -> str:
        if self._settings.kis_mock_enabled:
            return "mock-token"

        now = datetime.now(UTC)
        if self._token and self._token_expires_at and self._token_expires_at > now:
            return self._token

        if not self._settings.kis_app_key or not self._settings.kis_app_secret:
            raise ValueError("KIS API key/secret are required when mock mode is disabled.")

        async with httpx.AsyncClient(base_url=self._settings.kis_base_url, timeout=10.0) as client:
            response = await client.post(
                "/oauth2/tokenP",
                json={
                    "grant_type": "client_credentials",
                    "appkey": self._settings.kis_app_key,
                    "appsecret": self._settings.kis_app_secret,
                },
            )
            response.raise_for_status()
            payload = response.json()
            self._token = payload.get("access_token", "")
            expires_seconds = int(payload.get("expires_in", 3600))
            self._token_expires_at = now + timedelta(seconds=expires_seconds - 60)
            return self._token

    def _headers(self, tr_id: str) -> dict[str, str]:
        if not self._token:
            raise ValueError("KIS access token is not initialized.")
        return {
            "authorization": f"Bearer {self._token}",
            "appkey": self._settings.kis_app_key,
            "appsecret": self._settings.kis_app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }

    def _to_bar(self, request: MarketDataRequest, price: float) -> PriceBar:
        now = datetime.now(UTC)
        return PriceBar(
            symbol=request.symbol,
            market=request.market,
            timestamp=now,
            open=price,
            high=price,
            low=price,
            close=price,
            volume=0.0,
        )

    def _resolve_account_by_horizon(self, horizon: HorizonType | None) -> tuple[str, str]:
        if horizon == HorizonType.SHORT_TERM:
            cano = self._settings.kis_short_term_cano or self._settings.kis_cano or self._settings.kis_account_no
            acnt_prdt_cd = (
                self._settings.kis_short_term_acnt_prdt_cd
                or self._settings.kis_acnt_prdt_cd
                or self._settings.kis_product_code
            )
            return cano, acnt_prdt_cd

        if horizon == HorizonType.LONG_TERM:
            cano = self._settings.kis_long_term_cano or self._settings.kis_cano or self._settings.kis_account_no
            acnt_prdt_cd = (
                self._settings.kis_long_term_acnt_prdt_cd
                or self._settings.kis_acnt_prdt_cd
                or self._settings.kis_product_code
            )
            return cano, acnt_prdt_cd

        return (
            self._settings.kis_cano or self._settings.kis_account_no,
            self._settings.kis_acnt_prdt_cd or self._settings.kis_product_code,
        )

    @staticmethod
    def _extract_kis_code(payload: dict[str, Any]) -> str:
        return str(payload.get("msg_cd", payload.get("rt_cd", "")))

    @staticmethod
    def _is_retryable_kis_error(payload: dict[str, Any]) -> bool:
        msg_code = str(payload.get("msg_cd", ""))
        message = str(payload.get("msg1", "")).lower()
        retryable_codes = {
            "EGW00123",  # gateway timeout-like
            "EGW00124",
            "HTS0001",  # transient internal
            "OPSQ2001",  # temporary overload
        }
        return msg_code in retryable_codes or any(
            token in message for token in ["timeout", "temporarily", "잠시", "과부하", "재시도"]
        )

    @staticmethod
    def _assert_kis_success(payload: dict[str, Any]) -> None:
        rt_cd = str(payload.get("rt_cd", "0"))
        if rt_cd == "0":
            return
        msg_cd = payload.get("msg_cd", "UNKNOWN")
        msg1 = payload.get("msg1", "KIS request failed")
        raise ValueError(f"KIS error {msg_cd}: {msg1}")

    async def _request_json_with_retry(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        headers: dict[str, str],
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(1, self._settings.kis_retry_attempts + 1):
            try:
                response = await client.request(
                    method=method,
                    url=path,
                    headers=headers,
                    params=params,
                    json=json_body,
                )
                response.raise_for_status()
                payload = response.json()
                if str(payload.get("rt_cd", "0")) == "0":
                    return payload
                if self._is_retryable_kis_error(payload) and attempt < self._settings.kis_retry_attempts:
                    await asyncio.sleep(self._settings.kis_retry_delay_seconds * attempt)
                    continue
                self._assert_kis_success(payload)
                return payload
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt < self._settings.kis_retry_attempts:
                    await asyncio.sleep(self._settings.kis_retry_delay_seconds * attempt)
                    continue
                raise
        raise ValueError(f"KIS request failed after retries: {last_error}")

    async def get_market_data(self, request: MarketDataRequest) -> MarketDataResponse:
        await self._ensure_token()

        if self._settings.kis_mock_enabled:
            base = 100.0 if request.market == MarketType.US_STOCK else 70000.0
            bars: list[PriceBar] = []
            now = datetime.now(UTC)
            for i in range(request.lookback):
                drift = i * 0.2
                close = base + drift
                bars.append(
                    PriceBar(
                        symbol=request.symbol,
                        market=request.market,
                        timestamp=now - timedelta(days=request.lookback - i),
                        open=close - 0.5,
                        high=close + 0.8,
                        low=close - 1.0,
                        close=close,
                        volume=10000 + i * 10,
                    )
                )
            return MarketDataResponse(symbol=request.symbol, market=request.market, bars=bars)

        async with httpx.AsyncClient(base_url=self._settings.kis_base_url, timeout=10.0) as client:
            if request.market == MarketType.KR_STOCK:
                payload = await self._request_json_with_retry(
                    client=client,
                    method="GET",
                    path=self._settings.kis_domestic_quote_path,
                    headers=self._headers(self._settings.kis_domestic_quote_tr_id),
                    params={
                        "FID_COND_MRKT_DIV_CODE": "J",
                        "FID_INPUT_ISCD": request.symbol,
                    },
                )
                output = payload.get("output", {})
                price = float(output.get("stck_prpr", 0.0))
                return MarketDataResponse(
                    symbol=request.symbol,
                    market=request.market,
                    bars=[self._to_bar(request, price)],
                )

            if request.market == MarketType.US_STOCK:
                payload = await self._request_json_with_retry(
                    client=client,
                    method="GET",
                    path=self._settings.kis_overseas_quote_path,
                    headers=self._headers(self._settings.kis_overseas_quote_tr_id),
                    params={
                        "AUTH": "",
                        "EXCD": "NAS",
                        "SYMB": request.symbol,
                    },
                )
                output = payload.get("output", {})
                price = float(output.get("last", 0.0))
                return MarketDataResponse(
                    symbol=request.symbol,
                    market=request.market,
                    bars=[self._to_bar(request, price)],
                )

        raise ValueError(f"Unsupported market for KIS quote: {request.market}")

    async def place_order(self, request: OrderRequest) -> OrderResponse:
        await self._ensure_token()
        cano, acnt_prdt_cd = self._resolve_account_by_horizon(request.horizon)

        if self._settings.kis_mock_enabled:
            return OrderResponse(
                order_id=f"MOCK-{uuid4().hex[:10]}",
                symbol=request.symbol,
                market=request.market,
                side=request.side,
                quantity=request.quantity,
                status="FILLED",
                message="mock filled",
            )

        async with httpx.AsyncClient(base_url=self._settings.kis_base_url, timeout=10.0) as client:
            if request.market == MarketType.KR_STOCK:
                tr_id = (
                    self._settings.kis_domestic_buy_tr_id
                    if request.side == OrderSide.BUY
                    else self._settings.kis_domestic_sell_tr_id
                )
                payload = await self._request_json_with_retry(
                    client=client,
                    method="POST",
                    path=self._settings.kis_domestic_order_path,
                    headers=self._headers(tr_id),
                    json_body={
                        "CANO": cano,
                        "ACNT_PRDT_CD": acnt_prdt_cd,
                        "PDNO": request.symbol,
                        "ORD_DVSN": "01",
                        "ORD_QTY": str(request.quantity),
                        "ORD_UNPR": str(int(request.price or 0)),
                    },
                )
                return self._order_response_from_payload(request, payload)

            if request.market == MarketType.US_STOCK:
                tr_id = (
                    self._settings.kis_overseas_buy_tr_id
                    if request.side == OrderSide.BUY
                    else self._settings.kis_overseas_sell_tr_id
                )
                payload = await self._request_json_with_retry(
                    client=client,
                    method="POST",
                    path=self._settings.kis_overseas_order_path,
                    headers=self._headers(tr_id),
                    json_body={
                        "CANO": cano,
                        "ACNT_PRDT_CD": acnt_prdt_cd,
                        "OVRS_EXCG_CD": "NASD",
                        "PDNO": request.symbol,
                        "ORD_QTY": str(request.quantity),
                        "OVRS_ORD_UNPR": str(request.price or 0),
                        "ORD_SVR_DVSN_CD": "0",
                        "ORD_DVSN": "00",
                    },
                )
                return self._order_response_from_payload(request, payload)

        raise ValueError(f"Unsupported market for KIS order: {request.market}")

    def _order_response_from_payload(self, request: OrderRequest, payload: dict[str, Any]) -> OrderResponse:
        output = payload.get("output", {})
        return OrderResponse(
            order_id=str(output.get("ODNO", output.get("odno", f"LIVE-{uuid4().hex[:10]}"))),
            symbol=request.symbol,
            market=request.market,
            side=request.side,
            quantity=request.quantity,
            status="SENT",
            message=payload.get("msg1", ""),
        )

    async def amend_order(self, request: OrderAmendRequest) -> OrderResponse:
        await self._ensure_token()
        cano, acnt_prdt_cd = self._resolve_account_by_horizon(request.horizon)
        if self._settings.kis_mock_enabled:
            return OrderResponse(
                order_id=request.order_id,
                symbol=request.symbol,
                market=request.market,
                side=OrderSide.BUY,
                quantity=request.quantity,
                status="AMENDED",
                message="mock amended",
            )

        async with httpx.AsyncClient(base_url=self._settings.kis_base_url, timeout=10.0) as client:
            if request.market == MarketType.KR_STOCK:
                payload = await self._request_json_with_retry(
                    client=client,
                    method="POST",
                    path=self._settings.kis_domestic_amend_cancel_path,
                    headers=self._headers(self._settings.kis_domestic_amend_tr_id),
                    json_body={
                        "CANO": cano,
                        "ACNT_PRDT_CD": acnt_prdt_cd,
                        "KRX_FWDG_ORD_ORGNO": "",
                        "ORGN_ODNO": request.order_id,
                        "ORD_DVSN": "00",
                        "RVSE_CNCL_DVSN_CD": "01",
                        "ORD_QTY": str(request.quantity),
                        "ORD_UNPR": str(int(request.price or 0)),
                        "QTY_ALL_ORD_YN": "N",
                    },
                )
                self._assert_kis_success(payload)
                return OrderResponse(
                    order_id=request.order_id,
                    symbol=request.symbol,
                    market=request.market,
                    side=OrderSide.BUY,
                    quantity=request.quantity,
                    status="AMENDED",
                    message=payload.get("msg1", ""),
                )

            if request.market == MarketType.US_STOCK:
                payload = await self._request_json_with_retry(
                    client=client,
                    method="POST",
                    path=self._settings.kis_overseas_amend_cancel_path,
                    headers=self._headers(self._settings.kis_overseas_amend_tr_id),
                    json_body={
                        "CANO": cano,
                        "ACNT_PRDT_CD": acnt_prdt_cd,
                        "OVRS_EXCG_CD": "NASD",
                        "PDNO": request.symbol,
                        "ORGN_ODNO": request.order_id,
                        "RVSE_CNCL_DVSN_CD": "01",
                        "ORD_QTY": str(request.quantity),
                        "OVRS_ORD_UNPR": str(request.price or 0),
                    },
                )
                self._assert_kis_success(payload)
                return OrderResponse(
                    order_id=request.order_id,
                    symbol=request.symbol,
                    market=request.market,
                    side=OrderSide.BUY,
                    quantity=request.quantity,
                    status="AMENDED",
                    message=payload.get("msg1", ""),
                )
        raise ValueError(f"Unsupported market for KIS amend: {request.market}")

    async def cancel_order(self, request: OrderCancelRequest) -> OrderResponse:
        await self._ensure_token()
        cano, acnt_prdt_cd = self._resolve_account_by_horizon(request.horizon)
        if self._settings.kis_mock_enabled:
            return OrderResponse(
                order_id=request.order_id,
                symbol=request.symbol,
                market=request.market,
                side=OrderSide.BUY,
                quantity=request.quantity,
                status="CANCELED",
                message="mock canceled",
            )

        async with httpx.AsyncClient(base_url=self._settings.kis_base_url, timeout=10.0) as client:
            if request.market == MarketType.KR_STOCK:
                payload = await self._request_json_with_retry(
                    client=client,
                    method="POST",
                    path=self._settings.kis_domestic_amend_cancel_path,
                    headers=self._headers(self._settings.kis_domestic_cancel_tr_id),
                    json_body={
                        "CANO": cano,
                        "ACNT_PRDT_CD": acnt_prdt_cd,
                        "KRX_FWDG_ORD_ORGNO": "",
                        "ORGN_ODNO": request.order_id,
                        "ORD_DVSN": "00",
                        "RVSE_CNCL_DVSN_CD": "02",
                        "ORD_QTY": str(request.quantity),
                        "ORD_UNPR": "0",
                        "QTY_ALL_ORD_YN": "Y",
                    },
                )
                self._assert_kis_success(payload)
                return OrderResponse(
                    order_id=request.order_id,
                    symbol=request.symbol,
                    market=request.market,
                    side=OrderSide.BUY,
                    quantity=request.quantity,
                    status="CANCELED",
                    message=payload.get("msg1", ""),
                )

            if request.market == MarketType.US_STOCK:
                payload = await self._request_json_with_retry(
                    client=client,
                    method="POST",
                    path=self._settings.kis_overseas_amend_cancel_path,
                    headers=self._headers(self._settings.kis_overseas_cancel_tr_id),
                    json_body={
                        "CANO": cano,
                        "ACNT_PRDT_CD": acnt_prdt_cd,
                        "OVRS_EXCG_CD": "NASD",
                        "PDNO": request.symbol,
                        "ORGN_ODNO": request.order_id,
                        "RVSE_CNCL_DVSN_CD": "02",
                        "ORD_QTY": str(request.quantity),
                        "OVRS_ORD_UNPR": "0",
                    },
                )
                self._assert_kis_success(payload)
                return OrderResponse(
                    order_id=request.order_id,
                    symbol=request.symbol,
                    market=request.market,
                    side=OrderSide.BUY,
                    quantity=request.quantity,
                    status="CANCELED",
                    message=payload.get("msg1", ""),
                )
        raise ValueError(f"Unsupported market for KIS cancel: {request.market}")

    async def get_portfolio(self) -> PortfolioSnapshot:
        await self._ensure_token()

        if self._settings.kis_mock_enabled:
            return PortfolioSnapshot(total_equity=100_000_000, daily_pnl_ratio=0.0, positions=[])

        async with httpx.AsyncClient(base_url=self._settings.kis_base_url, timeout=10.0) as client:
            payload = await self._request_json_with_retry(
                client=client,
                method="GET",
                path=self._settings.kis_domestic_balance_path,
                headers=self._headers(self._settings.kis_domestic_balance_tr_id),
                params={
                    "CANO": self._settings.kis_cano or self._settings.kis_account_no,
                    "ACNT_PRDT_CD": self._settings.kis_acnt_prdt_cd or self._settings.kis_product_code,
                    "AFHR_FLPR_YN": "N",
                    "OFL_YN": "",
                    "INQR_DVSN": "01",
                    "UNPR_DVSN": "01",
                    "FUND_STTL_ICLD_YN": "N",
                    "FNCG_AMT_AUTO_RDPT_YN": "N",
                    "PRCS_DVSN": "00",
                    "CTX_AREA_FK100": "",
                    "CTX_AREA_NK100": "",
                },
            )
            output2 = payload.get("output2", [{}])
            total_equity = 0.0
            if output2:
                total_equity = float(output2[0].get("tot_evlu_amt", 0.0))

        return PortfolioSnapshot(total_equity=total_equity, daily_pnl_ratio=0.0, positions=[])

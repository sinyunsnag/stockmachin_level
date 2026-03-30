from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import MarketType


class PriceBar(BaseModel):
    symbol: str
    market: MarketType
    timestamp: datetime
    open: float = Field(ge=0)
    high: float = Field(ge=0)
    low: float = Field(ge=0)
    close: float = Field(ge=0)
    volume: float = Field(ge=0)


class MarketDataRequest(BaseModel):
    symbol: str
    market: MarketType
    lookback: int = Field(default=130, ge=30, le=500)


class MarketDataResponse(BaseModel):
    symbol: str
    market: MarketType
    bars: list[PriceBar]

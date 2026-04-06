from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import HorizonType, MarketType, OrderSide, OrderType


class OrderRequest(BaseModel):
    symbol: str
    market: MarketType
    horizon: HorizonType
    side: OrderSide
    quantity: float = Field(ge=0)
    quote_amount: float | None = Field(default=None, ge=0)
    order_type: OrderType = OrderType.MARKET
    price: float | None = Field(default=None, ge=0)
    idempotency_key: str

    @model_validator(mode="after")
    def validate_amounts(self) -> "OrderRequest":
        if self.market == MarketType.COIN and self.side == OrderSide.BUY:
            if (self.quote_amount is None or self.quote_amount <= 0) and self.quantity <= 0:
                raise ValueError("Coin buy order must have quote_amount or quantity.")
            return self

        if self.quantity <= 0:
            raise ValueError("Order quantity must be greater than zero.")
        return self


class OrderResponse(BaseModel):
    order_id: str
    symbol: str
    market: MarketType
    side: OrderSide
    quantity: float
    status: str
    message: str = ""


class OrderAmendRequest(BaseModel):
    market: MarketType
    horizon: HorizonType | None = None
    order_id: str
    symbol: str
    quantity: float = Field(ge=0)
    price: float | None = Field(default=None, ge=0)


class OrderCancelRequest(BaseModel):
    market: MarketType
    horizon: HorizonType | None = None
    order_id: str
    symbol: str
    quantity: float = Field(default=1, ge=0)


class Position(BaseModel):
    symbol: str
    market: MarketType
    quantity: float = Field(ge=0)
    avg_price: float = Field(ge=0)
    current_price: float = Field(ge=0)
    pnl_ratio: float = 0.0
    horizon: HorizonType


class PortfolioSnapshot(BaseModel):
    total_equity: float = Field(ge=0)
    daily_pnl_ratio: float = 0.0
    weekly_pnl_ratio: float = 0.0
    positions: list[Position] = Field(default_factory=list)


class RunOnceRequest(BaseModel):
    markets: list[MarketType] = Field(default_factory=list)
    horizons: list[HorizonType] = Field(default_factory=list)
    dry_run: bool = True


class RunOnceResponse(BaseModel):
    started_at: datetime
    finished_at: datetime
    dry_run: bool
    signal_count: int
    order_count: int
    orders: list[OrderResponse] = Field(default_factory=list)


class OrdersPreviewRequest(BaseModel):
    market: MarketType
    horizon: HorizonType
    symbols: list[str] = Field(default_factory=list, min_length=1)


class OrdersPreviewResponse(BaseModel):
    market: MarketType
    horizon: HorizonType
    proposed_orders: list[OrderRequest]


class OrdersListResponse(BaseModel):
    orders: list[OrderResponse] = Field(default_factory=list)


class SchedulerJobInfo(BaseModel):
    job_id: str
    name: str
    next_run_time: datetime | None = None


class SchedulerRunInfo(BaseModel):
    id: int
    job_name: str
    started_at: datetime
    ended_at: datetime | None = None
    status: str
    error_message: str = ""


class SchedulerStatusResponse(BaseModel):
    running: bool
    jobs: list[SchedulerJobInfo] = Field(default_factory=list)
    recent_runs: list[SchedulerRunInfo] = Field(default_factory=list)


class MonitoringStatusResponse(BaseModel):
    run_in_progress: bool
    emergency_stop_enabled: bool
    live_trading_enabled: bool
    last_run_started_at: datetime | None = None
    last_run_finished_at: datetime | None = None
    last_run_status: str
    last_error: str = ""
    total_runs: int
    successful_runs: int
    failed_runs: int
    total_signals: int
    total_orders: int
    rejected_orders: int


class EmergencyStopRequest(BaseModel):
    enabled: bool

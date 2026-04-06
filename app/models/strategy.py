from datetime import date

from pydantic import BaseModel, Field

from app.models.enums import HorizonType, MarketType, SignalAction


class StrategyTarget(BaseModel):
    symbol: str
    market: MarketType
    target_weight: float = Field(default=0.0, ge=0, le=1)


class StrategyRunRequest(BaseModel):
    market: MarketType
    horizon: HorizonType
    symbols: list[str] = Field(default_factory=list, min_length=1)
    run_date: date | None = None


class StrategySignal(BaseModel):
    strategy_key: str
    symbol: str
    market: MarketType
    horizon: HorizonType
    action: SignalAction
    score: float
    reason: str


class StrategyRunResponse(BaseModel):
    market: MarketType
    horizon: HorizonType
    signals: list[StrategySignal]


class BacktestRequest(BaseModel):
    market: MarketType
    horizon: HorizonType
    symbols: list[str] = Field(default_factory=list, min_length=1)
    start_date: date
    end_date: date


class BacktestResultItem(BaseModel):
    symbol: str
    total_return_ratio: float
    max_drawdown_ratio: float
    win_rate_ratio: float
    trade_count: int = 0
    avg_r_multiple: float = 0.0
    expectancy_ratio: float = 0.0
    recommended_trades_per_week: str = "1-3"


class BacktestResponse(BaseModel):
    market: MarketType
    horizon: HorizonType
    results: list[BacktestResultItem]

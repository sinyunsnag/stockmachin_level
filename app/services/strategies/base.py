from dataclasses import dataclass
from typing import Protocol

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType
from app.models.market import PriceBar
from app.models.strategy import StrategySignal


class StrategyModule(Protocol):
    market: MarketType
    horizon: HorizonType

    def generate_signal(
        self,
        symbol: str,
        prices: list[float],
        settings: AppSettings,
        bars: list[PriceBar] | None = None,
    ) -> StrategySignal:
        ...


@dataclass(frozen=True)
class StrategyKey:
    market: MarketType
    horizon: HorizonType


class StrategyRegistry:
    def __init__(self, strategies: list[StrategyModule]):
        self._strategies = {
            StrategyKey(strategy.market, strategy.horizon): strategy for strategy in strategies
        }

    def get(self, market: MarketType, horizon: HorizonType) -> StrategyModule:
        key = StrategyKey(market=market, horizon=horizon)
        if key not in self._strategies:
            raise ValueError(f"No strategy configured for market={market} horizon={horizon}")
        return self._strategies[key]

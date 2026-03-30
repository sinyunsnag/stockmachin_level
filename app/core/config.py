from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RiskConfig(BaseModel):
    max_order_notional_ratio: float = Field(default=0.1, gt=0, le=1)
    daily_loss_limit_ratio: float = Field(default=0.03, gt=0, le=1)
    stop_loss_ratio: float = Field(default=0.02, gt=0, le=1)
    take_profit_ratio: float = Field(default=0.05, gt=0, le=1)


class ShortTermStrategyConfig(BaseModel):
    short_ma_window: int = Field(default=20, ge=2)
    long_ma_window: int = Field(default=60, ge=10)
    momentum_window: int = Field(default=10, ge=2)
    momentum_threshold: float = Field(default=0.02)


class LongTermStrategyConfig(BaseModel):
    trend_window: int = Field(default=120, ge=30)
    rebalance_interval_days: int = Field(default=30, ge=1)
    rebalance_band: float = Field(default=0.05, ge=0, le=1)
    volatility_cap_ratio: float = Field(default=0.3, gt=0, le=1)


class MarketRegimeConfig(BaseModel):
    enabled: bool = True
    lookback_days: int = Field(default=20, ge=5, le=180)
    min_breadth_ratio: float = Field(default=0.5, ge=0.0, le=1.0)
    min_avg_return_ratio: float = Field(default=0.0, ge=-1.0, le=1.0)
    min_symbol_return_ratio: float = Field(default=0.01, ge=-1.0, le=2.0)
    top_symbols_per_market: int = Field(default=5, ge=1, le=100)


class SchedulerConfig(BaseModel):
    enabled: bool = True
    timezone: str = "Asia/Seoul"
    dry_run: bool = True
    kr_short_term_interval_minutes: int = Field(default=3, ge=1, le=30)
    us_short_term_interval_minutes: int = Field(default=3, ge=1, le=30)
    coin_short_term_interval_minutes: int = Field(default=3, ge=1, le=30)
    long_term_check_hour: int = Field(default=9, ge=0, le=23)
    long_term_check_minute: int = Field(default=0, ge=0, le=59)


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Stock Machine Auto Trading API"
    app_env: Literal["local", "dev", "prod"] = "local"
    api_prefix: str = "/api/v1"

    kis_app_key: str = ""
    kis_app_secret: str = ""
    kis_base_url: str = "https://openapi.koreainvestment.com:9443"
    kis_mock_enabled: bool = True
    kis_account_no: str = ""
    kis_product_code: str = ""
    kis_hts_id: str = ""
    kis_cano: str = ""
    kis_acnt_prdt_cd: str = ""
    kis_short_term_cano: str = ""
    kis_short_term_acnt_prdt_cd: str = ""
    kis_long_term_cano: str = ""
    kis_long_term_acnt_prdt_cd: str = ""
    kis_domestic_quote_path: str = "/uapi/domestic-stock/v1/quotations/inquire-price"
    kis_domestic_quote_tr_id: str = "FHKST01010100"
    kis_overseas_quote_path: str = "/uapi/overseas-price/v1/quotations/price"
    kis_overseas_quote_tr_id: str = "HHDFS00000300"
    kis_domestic_order_path: str = "/uapi/domestic-stock/v1/trading/order-cash"
    kis_domestic_buy_tr_id: str = "TTTC0802U"
    kis_domestic_sell_tr_id: str = "TTTC0801U"
    kis_overseas_order_path: str = "/uapi/overseas-stock/v1/trading/order"
    kis_overseas_buy_tr_id: str = "TTTT1002U"
    kis_overseas_sell_tr_id: str = "TTTT1006U"
    kis_domestic_amend_cancel_path: str = "/uapi/domestic-stock/v1/trading/order-rvsecncl"
    kis_domestic_amend_tr_id: str = "TTTC0803U"
    kis_domestic_cancel_tr_id: str = "TTTC0804U"
    kis_overseas_amend_cancel_path: str = "/uapi/overseas-stock/v1/trading/order-rvsecncl"
    kis_overseas_amend_tr_id: str = "TTTT1004U"
    kis_overseas_cancel_tr_id: str = "TTTT1005U"
    kis_retry_attempts: int = Field(default=3, ge=1, le=5)
    kis_retry_delay_seconds: float = Field(default=0.5, ge=0.1, le=5.0)
    live_trading_enabled: bool = False
    kis_domestic_balance_path: str = "/uapi/domestic-stock/v1/trading/inquire-balance"
    kis_domestic_balance_tr_id: str = "TTTC8434R"
    upbit_base_url: str = "https://api.upbit.com"
    upbit_access_key: str = ""
    upbit_secret_key: str = ""
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/stockmachine"

    us_stock_enabled: bool = True
    kr_stock_enabled: bool = True
    coin_enabled: bool = False
    coin_buy_policy: Literal["KRW_AMOUNT", "VOLUME"] = "KRW_AMOUNT"
    coin_buy_krw_amount: float = Field(default=10000.0, ge=5000.0)
    coin_buy_volume: float = Field(default=0.0001, gt=0.0)
    coin_sell_volume: float = Field(default=0.0001, gt=0.0)
    stock_order_notional_ratio: float = Field(default=0.02, gt=0.0, le=0.2)

    short_term: ShortTermStrategyConfig = ShortTermStrategyConfig()
    long_term: LongTermStrategyConfig = LongTermStrategyConfig()
    market_regime: MarketRegimeConfig = MarketRegimeConfig()
    risk: RiskConfig = RiskConfig()
    scheduler: SchedulerConfig = SchedulerConfig()


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings()

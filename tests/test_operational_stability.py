import pytest

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType
from app.models.trading import RunOnceRequest
from app.services.monitoring_service import MonitoringService
from app.services.scheduler_service import SchedulerService


@pytest.mark.asyncio
async def test_live_trading_guard_blocks_when_disabled(
    scheduler_service: SchedulerService,
) -> None:
    scheduler_service._settings.kis_mock_enabled = False
    scheduler_service._settings.live_trading_enabled = False

    with pytest.raises(RuntimeError, match="Live trading is disabled"):
        await scheduler_service.run_once(
            RunOnceRequest(
                markets=[MarketType.KR_STOCK],
                horizons=[HorizonType.SHORT_TERM],
                dry_run=False,
            )
        )


@pytest.mark.asyncio
async def test_emergency_stop_blocks_live_run(
    scheduler_service: SchedulerService,
) -> None:
    scheduler_service._settings.kis_mock_enabled = True
    scheduler_service._monitoring_service.set_emergency_stop(True)

    with pytest.raises(RuntimeError, match="Emergency stop is enabled"):
        await scheduler_service.run_once(
            RunOnceRequest(
                markets=[MarketType.KR_STOCK],
                horizons=[HorizonType.SHORT_TERM],
                dry_run=False,
            )
        )


def test_monitoring_service_snapshot_defaults() -> None:
    monitoring = MonitoringService()
    snapshot = monitoring.snapshot()
    assert snapshot["run_in_progress"] is False
    assert snapshot["total_runs"] == 0
    assert snapshot["last_run_status"] == "IDLE"

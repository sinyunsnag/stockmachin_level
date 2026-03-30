import pytest

from app.core.config import AppSettings
from app.services.scheduler_runtime_service import SchedulerRuntimeService
from app.services.scheduler_service import SchedulerService


@pytest.mark.asyncio
async def test_scheduler_runtime_registers_jobs(
    scheduler_service: SchedulerService,
    settings: AppSettings,
) -> None:
    settings.coin_enabled = True
    runtime = SchedulerRuntimeService(scheduler_service=scheduler_service, settings=settings)
    await runtime.start()
    jobs = runtime.list_jobs()
    await runtime.shutdown()

    job_ids = {job["job_id"] for job in jobs}
    assert "kr_short_term" in job_ids
    assert "us_short_term" in job_ids
    assert "coin_short_term" in job_ids
    assert "long_term_rebalance" in job_ids

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import AppSettings
from app.models.enums import HorizonType, MarketType
from app.models.trading import RunOnceRequest
from app.services.scheduler_service import SchedulerService


class SchedulerRuntimeService:
    def __init__(self, scheduler_service: SchedulerService, settings: AppSettings):
        self._scheduler_service = scheduler_service
        self._settings = settings
        self._scheduler = AsyncIOScheduler(timezone=settings.scheduler.timezone)
        self._started = False

    async def start(self) -> None:
        if not self._settings.scheduler.enabled or self._started:
            return

        self._scheduler.add_job(
            self._run_market_horizon,
            trigger=IntervalTrigger(minutes=self._settings.scheduler.kr_short_term_interval_minutes),
            id="kr_short_term",
            args=[MarketType.KR_STOCK, HorizonType.SHORT_TERM, "KR_SHORT_TERM"],
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
        self._scheduler.add_job(
            self._run_market_horizon,
            trigger=IntervalTrigger(minutes=self._settings.scheduler.us_short_term_interval_minutes),
            id="us_short_term",
            args=[MarketType.US_STOCK, HorizonType.SHORT_TERM, "US_SHORT_TERM"],
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
        if self._settings.coin_enabled:
            self._scheduler.add_job(
                self._run_market_horizon,
                trigger=IntervalTrigger(minutes=self._settings.scheduler.coin_short_term_interval_minutes),
                id="coin_short_term",
                args=[MarketType.COIN, HorizonType.SHORT_TERM, "COIN_SHORT_TERM"],
                max_instances=1,
                coalesce=True,
                misfire_grace_time=60,
            )
        self._scheduler.add_job(
            self._run_long_term_rebalance,
            trigger=CronTrigger(
                hour=self._settings.scheduler.long_term_check_hour,
                minute=self._settings.scheduler.long_term_check_minute,
            ),
            id="long_term_rebalance",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )

        self._scheduler.start()
        self._started = True

    async def shutdown(self) -> None:
        if not self._started:
            return
        self._scheduler.shutdown(wait=False)
        self._started = False

    def is_running(self) -> bool:
        return self._started

    def list_jobs(self) -> list[dict]:
        jobs = self._scheduler.get_jobs()
        return [
            {
                "job_id": job.id,
                "name": str(job.name),
                "next_run_time": job.next_run_time,
            }
            for job in jobs
        ]

    async def trigger_job(self, job_id: str) -> None:
        job_map = {
            "kr_short_term": (MarketType.KR_STOCK, HorizonType.SHORT_TERM, "KR_SHORT_TERM_MANUAL"),
            "us_short_term": (MarketType.US_STOCK, HorizonType.SHORT_TERM, "US_SHORT_TERM_MANUAL"),
            "long_term_rebalance": (None, None, "LONG_TERM_REBALANCE_MANUAL"),
        }
        if job_id not in job_map:
            raise ValueError(f"Unknown job id: {job_id}")

        market, horizon, job_name = job_map[job_id]
        if market and horizon:
            await self._run_market_horizon(market=market, horizon=horizon, job_name=job_name)
            return
        await self._run_long_term_rebalance(job_name=job_name)

    async def _run_market_horizon(self, market: MarketType, horizon: HorizonType, job_name: str) -> None:
        await self._scheduler_service.run_once(
            RunOnceRequest(markets=[market], horizons=[horizon], dry_run=self._settings.scheduler.dry_run),
            job_name=job_name,
        )

    async def _run_long_term_rebalance(self, job_name: str = "LONG_TERM_REBALANCE") -> None:
        await self._scheduler_service.run_once(
            RunOnceRequest(
                markets=[MarketType.KR_STOCK, MarketType.US_STOCK],
                horizons=[HorizonType.LONG_TERM],
                dry_run=self._settings.scheduler.dry_run,
            ),
            job_name=job_name,
        )

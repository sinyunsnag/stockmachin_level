from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import OrderEvent, PositionSnapshotEvent, SchedulerRunEvent, StrategySignalEvent
from app.models.strategy import StrategySignal
from app.models.trading import OrderRequest, OrderResponse, PortfolioSnapshot


class TradingEventRepository:
    def __init__(self, session_factory: async_sessionmaker):
        self._session_factory = session_factory

    async def save_signals(self, signals: list[StrategySignal]) -> None:
        if not signals:
            return

        async with self._session_factory() as session:
            session.add_all(
                [
                    StrategySignalEvent(
                        strategy_key=signal.strategy_key,
                        market=signal.market.value,
                        horizon=signal.horizon.value,
                        symbol=signal.symbol,
                        action=signal.action.value,
                        score=signal.score,
                        reason=signal.reason,
                    )
                    for signal in signals
                ]
            )
            await session.commit()

    async def save_orders(
        self,
        order_requests: list[OrderRequest],
        order_responses: list[OrderResponse],
        event_type: str = "PLACE",
    ) -> None:
        if not order_responses:
            return

        async with self._session_factory() as session:
            events: list[OrderEvent] = []
            for idx, response in enumerate(order_responses):
                request = order_requests[idx] if idx < len(order_requests) else None
                events.append(
                    OrderEvent(
                        idempotency_key=request.idempotency_key if request else "unknown",
                        event_type=event_type,
                        broker_order_id=response.order_id,
                        market=response.market.value,
                        symbol=response.symbol,
                        side=response.side.value,
                        quantity=response.quantity,
                        status=response.status,
                        message=response.message,
                        raw_response=response.model_dump_json(),
                    )
                )
            session.add_all(events)
            await session.commit()

    async def save_single_order_event(
        self,
        *,
        response: OrderResponse,
        idempotency_key: str,
        event_type: str,
    ) -> None:
        async with self._session_factory() as session:
            session.add(
                OrderEvent(
                    idempotency_key=idempotency_key,
                    event_type=event_type,
                    broker_order_id=response.order_id,
                    market=response.market.value,
                    symbol=response.symbol,
                    side=response.side.value,
                    quantity=response.quantity,
                    status=response.status,
                    message=response.message,
                    raw_response=response.model_dump_json(),
                )
            )
            await session.commit()

    async def save_position_snapshot(self, snapshot: PortfolioSnapshot) -> None:
        if not snapshot.positions:
            return

        async with self._session_factory() as session:
            session.add_all(
                [
                    PositionSnapshotEvent(
                        market=position.market.value,
                        symbol=position.symbol,
                        quantity=position.quantity,
                        avg_price=position.avg_price,
                        current_price=position.current_price,
                        pnl_ratio=position.pnl_ratio,
                        horizon=position.horizon.value,
                    )
                    for position in snapshot.positions
                ]
            )
            await session.commit()

    async def create_scheduler_run(self, job_name: str) -> int:
        async with self._session_factory() as session:
            event = SchedulerRunEvent(job_name=job_name, status="RUNNING")
            session.add(event)
            await session.commit()
            await session.refresh(event)
            return event.id

    async def finish_scheduler_run(self, run_id: int, status: str, error_message: str = "") -> None:
        async with self._session_factory() as session:
            result = await session.execute(select(SchedulerRunEvent).where(SchedulerRunEvent.id == run_id))
            event = result.scalar_one_or_none()
            if event is None:
                return
            event.status = status
            event.error_message = error_message
            event.ended_at = datetime.now(UTC)
            await session.commit()

    async def list_recent_scheduler_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SchedulerRunEvent).order_by(SchedulerRunEvent.started_at.desc()).limit(limit)
            )
            rows = result.scalars().all()
            return [
                {
                    "id": row.id,
                    "job_name": row.job_name,
                    "started_at": row.started_at,
                    "ended_at": row.ended_at,
                    "status": row.status,
                    "error_message": row.error_message,
                }
                for row in rows
            ]

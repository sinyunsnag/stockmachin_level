from datetime import UTC, datetime
from typing import Any


class MonitoringService:
    def __init__(self) -> None:
        self._emergency_stop_enabled = False
        self._run_in_progress = False
        self._last_run_started_at: datetime | None = None
        self._last_run_finished_at: datetime | None = None
        self._last_run_status: str = "IDLE"
        self._last_error: str = ""
        self._total_runs = 0
        self._successful_runs = 0
        self._failed_runs = 0
        self._total_signals = 0
        self._total_orders = 0
        self._rejected_orders = 0

    def set_emergency_stop(self, enabled: bool) -> None:
        self._emergency_stop_enabled = enabled

    def is_emergency_stop_enabled(self) -> bool:
        return self._emergency_stop_enabled

    def is_run_in_progress(self) -> bool:
        return self._run_in_progress

    def mark_run_started(self) -> None:
        self._run_in_progress = True
        self._last_run_started_at = datetime.now(UTC)
        self._last_run_status = "RUNNING"
        self._last_error = ""
        self._total_runs += 1

    def mark_run_finished(self, success: bool, error_message: str = "") -> None:
        self._run_in_progress = False
        self._last_run_finished_at = datetime.now(UTC)
        if success:
            self._last_run_status = "SUCCESS"
            self._successful_runs += 1
            self._last_error = ""
        else:
            self._last_run_status = "FAILED"
            self._failed_runs += 1
            self._last_error = error_message

    def add_execution_counters(self, signal_count: int, order_count: int, rejected_order_count: int) -> None:
        self._total_signals += signal_count
        self._total_orders += order_count
        self._rejected_orders += rejected_order_count

    def snapshot(self) -> dict[str, Any]:
        return {
            "run_in_progress": self._run_in_progress,
            "emergency_stop_enabled": self._emergency_stop_enabled,
            "last_run_started_at": self._last_run_started_at,
            "last_run_finished_at": self._last_run_finished_at,
            "last_run_status": self._last_run_status,
            "last_error": self._last_error,
            "total_runs": self._total_runs,
            "successful_runs": self._successful_runs,
            "failed_runs": self._failed_runs,
            "total_signals": self._total_signals,
            "total_orders": self._total_orders,
            "rejected_orders": self._rejected_orders,
        }

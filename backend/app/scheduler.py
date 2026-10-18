from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from .config import config
from .database import SessionLocal
from .models import PipelineRun, SystemSetting
from .pipeline import run_pipeline


class PipelineScheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self.next_run_at: datetime | None = None

    @property
    def running(self) -> bool:
        return bool(self._task and not self._task.done())

    def _interval_minutes(self) -> int:
        with SessionLocal() as db:
            settings = db.get(SystemSetting, 1)
            return settings.update_interval_minutes if settings else 15

    async def start(self) -> None:
        if not config.scheduler_enabled or self.running:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="nckh-pipeline-scheduler")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            await self._task
        self._task = None
        self.next_run_at = None

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            interval = self._interval_minutes()
            now = datetime.now(timezone.utc)
            elapsed_minutes = now.hour * 60 + now.minute
            next_minute = ((elapsed_minutes // interval) + 1) * interval
            next_day = next_minute >= 24 * 60
            if next_day:
                next_minute %= 24 * 60
                base = (now + timedelta(days=1)).date()
            else:
                base = now.date()
            self.next_run_at = datetime(
                base.year,
                base.month,
                base.day,
                next_minute // 60,
                next_minute % 60,
                tzinfo=timezone.utc,
            )
            timeout = max(1.0, (self.next_run_at - now).total_seconds())
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=timeout)
                continue
            except asyncio.TimeoutError:
                pass
            try:
                await asyncio.to_thread(
                    run_pipeline, "scheduler", self.next_run_at
                )
            except Exception:
                # The failed run is already persisted by run_pipeline. Keep the
                # scheduler alive for the next interval.
                continue

    def status(self) -> dict:
        with SessionLocal() as db:
            settings = db.get(SystemSetting, 1)
            last_run = db.scalar(
                select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(1)
            )
            return {
                "scheduler_enabled": config.scheduler_enabled,
                "scheduler_running": self.running,
                "interval_minutes": settings.update_interval_minutes if settings else 15,
                "next_run_at": self.next_run_at,
                "last_run": last_run,
            }


scheduler = PipelineScheduler()


"""
Scheduled Background Maintenance Jobs / Cron (backend/scheduler.py)
Runs a periodic async maintenance job during FastAPI lifespan:
- Prunes expired TTL entries from the in-memory cache
- Cleans stale temporary files (`temp_*`) older than 1 hour in `./storage`
- Records job run timestamps & counters exposed via `GET /api/system/jobs`
"""

import asyncio
import logging
import time
from typing import Any, Dict, Optional

from cache import cache
from config import STORAGE_DIR
from database import now_iso

logger = logging.getLogger("omniscient.scheduler")


class MaintenanceScheduler:
    def __init__(self, interval_seconds: int = 300) -> None:
        self.interval_seconds = max(5, interval_seconds)
        self._task: Optional[asyncio.Task] = None
        self._is_executing: bool = False
        self.runs_completed: int = 0
        self.skipped_overlaps: int = 0
        self.last_run_at: Optional[str] = None
        self.last_summary: Dict[str, Any] = {}

    def run_once(self) -> Dict[str, Any]:
        if self._is_executing:
            self.skipped_overlaps += 1
            return {"skipped": True, "reason": "previous_run_in_progress"}

        self._is_executing = True
        try:
            pruned_cache = cache.prune_expired()
            cleaned_temp_files = 0
            cutoff = time.time() - 3600
            if STORAGE_DIR.exists():
                for path in STORAGE_DIR.glob("temp_*"):
                    try:
                        if path.is_file() and path.stat().st_mtime < cutoff:
                            path.unlink(missing_ok=True)
                            cleaned_temp_files += 1
                    except OSError:
                        pass

            self.runs_completed += 1
            self.last_run_at = now_iso()
            self.last_summary = {
                "pruned_cache_keys": pruned_cache,
                "cleaned_temp_files": cleaned_temp_files,
                "ran_at": self.last_run_at,
            }
            return self.last_summary
        finally:
            self._is_executing = False

    async def _loop(self) -> None:
        while True:
            try:
                self.run_once()
            except Exception as exc:
                logger.warning("Scheduled maintenance job failed: %s", exc)
            await asyncio.sleep(self.interval_seconds)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def status(self) -> Dict[str, Any]:
        return {
            "job_name": "workspace_maintenance_cron",
            "interval_seconds": self.interval_seconds,
            "running": self._task is not None and not self._task.done(),
            "runs_completed": self.runs_completed,
            "last_run_at": self.last_run_at,
            "last_summary": self.last_summary,
        }


scheduler = MaintenanceScheduler(interval_seconds=300)

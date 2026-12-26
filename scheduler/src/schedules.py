"""Cron schedules kept in the database, safe with any number of replicas.

Every replica polls for due schedules and claims each one with a row lock, so a
run starts exactly once and schedule changes are seen by all of them.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta

from cortex_common.db import session_scope
from cortex_common.models import ScheduledTrigger, utcnow
from cortex_common.service import cancel
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert

from .cron import build_trigger
from .service import JobActive, cancel_running_jobs, reap_dead_jobs, submit

logger = logging.getLogger("cortex.scheduler.cron")

_loop_task: asyncio.Task | None = None


def next_run(cron_expr: str, after: datetime) -> datetime:
    upcoming = build_trigger(cron_expr).get_next_fire_time(None, after)
    if upcoming is None:
        raise ValueError("it never matches a date")
    return upcoming


async def _run_scheduled(model_name: str) -> None:
    try:
        await submit(model_name, "scheduled", {})
    except JobActive as exc:
        logger.info("Skipping scheduled run: %s", exc)
    except Exception:
        logger.exception("Scheduled retraining of %s failed to start", model_name)


async def fire_due() -> None:
    now = utcnow()
    # A run missed by more than this (for example during an outage) is skipped.
    grace = timedelta(seconds=int(os.getenv("SCHEDULE_GRACE_SECONDS", "300")))
    due = []
    async with session_scope() as db:
        rows = await db.scalars(
            select(ScheduledTrigger)
            .where(
                ScheduledTrigger.enabled == "true",
                or_(
                    ScheduledTrigger.next_run_at.is_(None),
                    ScheduledTrigger.next_run_at <= now,
                ),
            )
            .with_for_update(skip_locked=True)
        )
        for row in rows:
            try:
                upcoming = next_run(row.cron_expr, now + timedelta(seconds=1))
            except ValueError as exc:
                logger.error("Disabling schedule of %s: %s", row.model_name, exc)
                row.enabled = "false"
                continue
            if row.next_run_at and now - row.next_run_at <= grace:
                due.append(row.model_name)
            row.next_run_at = upcoming
        await db.commit()
    for model_name in due:
        await _run_scheduled(model_name)


async def register(model_name: str, cron_expr: str) -> None:
    values = {
        "cron_expr": cron_expr,
        "enabled": "true",
        "next_run_at": next_run(cron_expr, utcnow()),  # also validates
        "updated_at": utcnow(),
    }
    async with session_scope() as db:
        await db.execute(
            insert(ScheduledTrigger)
            .values(model_name=model_name, **values)
            .on_conflict_do_update(index_elements=["model_name"], set_=values)
        )
        await db.commit()


async def remove(model_name: str) -> bool:
    async with session_scope() as db:
        row = await db.scalar(
            select(ScheduledTrigger).where(ScheduledTrigger.model_name == model_name)
        )
        if not row:
            return False
        await db.delete(row)
        await db.commit()
    return True


async def _loop() -> None:
    interval = float(os.getenv("SCHEDULER_POLL_SECONDS", "10"))
    while True:
        try:
            await reap_dead_jobs()
            await fire_due()
        except Exception:
            logger.exception("Scheduler poll failed")
        await asyncio.sleep(interval)


async def start() -> None:
    global _loop_task
    _loop_task = asyncio.create_task(_loop())


async def stop() -> None:
    await cancel(_loop_task)
    await cancel_running_jobs()

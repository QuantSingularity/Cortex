"""Cortex Scheduler: manual, cron and drift triggered retraining."""

from cortex_common.service import create_app

from . import schedules
from .routers import jobs

app = create_app(
    name="cortex-scheduler",
    title="Cortex Scheduler",
    description="Retraining jobs with cron and drift triggers",
    routers=[(jobs.router, "/jobs", "Jobs")],
    startup=schedules.start,
    shutdown=schedules.stop,
)

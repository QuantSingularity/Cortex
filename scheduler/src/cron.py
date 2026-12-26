"""Standard five field cron expressions for APScheduler.

APScheduler numbers weekdays from Monday, cron numbers them from Sunday, and
cron fires on either field when both day of month and weekday are restricted.
Both differences are handled here.
"""

from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger

_DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]


def _day(token: str) -> int:
    if token in _DAYS:
        return _DAYS.index(token)
    if token.isdigit() and 0 <= int(token) <= 7:
        return int(token)
    raise ValueError(f"Invalid day of week '{token}'")


def _weekdays(field: str) -> str:
    """Expand a cron weekday field into APScheduler day names."""
    if field == "*":
        return "*"
    days = set()
    for part in field.lower().split(","):
        base, slash, step_text = part.partition("/")
        if slash and not (step_text.isdigit() and int(step_text) > 0):
            raise ValueError(f"Invalid step in '{part}'")
        step = int(step_text) if slash else 1
        if base == "*":
            low, high = 0, 6
        elif "-" in base:
            low, high = (_day(t) for t in base.split("-", 1))
            if high == 0 and low > 0:
                high = 7  # "fri-sun"
        else:
            low = _day(base)
            high = 6 if slash else low
        if low > high:
            raise ValueError(f"Invalid day of week range '{part}'")
        days.update(day % 7 for day in range(low, high + 1, step))
    return ",".join(_DAYS[day] for day in sorted(days))


def build_trigger(expression: str) -> BaseTrigger:
    parts = expression.split()
    if len(parts) != 5:
        raise ValueError("A cron expression needs exactly five fields")
    minute, hour, day, month, weekday = parts
    weekdays = _weekdays(weekday)
    common = {"minute": minute, "hour": hour, "month": month, "timezone": "UTC"}
    if not day.startswith("*") and not weekday.startswith("*"):
        return OrTrigger(
            [
                CronTrigger(day=day, **common),
                CronTrigger(day_of_week=weekdays, **common),
            ]
        )
    return CronTrigger(day=day, day_of_week=weekdays, **common)

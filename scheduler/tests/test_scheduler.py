import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from src.cron import build_trigger
from src.schedules import next_run
from src.trainer import TrainingError, train

# Wednesday
START = datetime(2026, 12, 23, tzinfo=timezone.utc)
EXAMPLE = Path(__file__).parents[1] / "trainers" / "example_trainer.py"


def _next(expression):
    return build_trigger(expression).get_next_fire_time(None, START)


@pytest.mark.parametrize(
    "expression,weekday",
    [
        ("0 2 * * 0", "Sunday"),
        ("0 2 * * 7", "Sunday"),
        ("0 2 * * 1", "Monday"),
        ("0 2 * * sat", "Saturday"),
        ("0 2 * * fri-sun", "Friday"),
        ("0 2 * * 4-5", "Thursday"),
    ],
)
def test_weekdays_follow_cron_numbering(expression, weekday):
    assert _next(expression).strftime("%A") == weekday


def test_day_of_month_and_weekday_are_alternatives():
    # The 1st is a Friday in January 2027, so Sunday the 27th comes first.
    assert _next("0 0 1 * 0").day == 27


@pytest.mark.parametrize(
    "expression",
    ["every day", "99 2 * * *", "0 2 * *", "0 2 * * 8", "0 2 * * */0", "a b c d e"],
)
def test_invalid_expressions_raise(expression):
    with pytest.raises(ValueError):
        build_trigger(expression)


def test_a_date_that_never_comes_is_rejected():
    with pytest.raises(ValueError):
        next_run("0 0 30 2 *", datetime.now(timezone.utc))


def test_example_trainer_produces_a_model(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.setenv("TRAINER_COMMAND", f"{sys.executable} {EXAMPLE}")
    output = asyncio.run(train("fraud", "manual", "v1"))
    assert (tmp_path / "fraud" / "v1.joblib").is_file()
    assert output.metrics["auc"] > 0.7


@pytest.mark.parametrize(
    "command,message",
    [("", "No trainer"), ("false", "exited"), ("true", "result.json")],
)
def test_training_failures_are_reported(monkeypatch, command, message):
    monkeypatch.setenv("TRAINER_COMMAND", command)
    with pytest.raises(TrainingError, match=message):
        asyncio.run(train("fraud", "manual", "v1"))

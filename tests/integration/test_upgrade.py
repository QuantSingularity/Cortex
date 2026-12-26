"""Migrating a database created by the first release, including bad rows."""

import asyncio
import os
from pathlib import Path

import pytest
from cortex_common.migrate import migrate

LEGACY = Path(__file__).with_name("legacy_schema.sql")

BAD_ROWS = """
INSERT INTO registered_models (name) VALUES ('m');
INSERT INTO model_versions (model_name, version, stage, artifact_uri)
VALUES ('m', '1', 'production', 'x'), ('m', '2', 'production', 'x');
INSERT INTO model_deployments (id, model_name, version, artifact_uri, is_active,
                               config, deployed_at)
VALUES (1, 'm', '1', 'x', TRUE, '{}', NOW() - INTERVAL '1 day'),
       (2, 'm', '2', 'x', TRUE, '{}', NOW());
INSERT INTO retraining_jobs (model_name, trigger_type, status)
VALUES ('m', 'manual', 'running'), ('m', 'drift', 'running');
INSERT INTO feature_values
    (feature_group, entity_id, feature_name, feature_value, event_timestamp)
VALUES ('g', 'e', 'a', '1', '2026-01-01'), ('g', 'e', 'a', '2', '2026-01-01');
"""


async def _upgrade(url: str) -> dict:
    import asyncpg

    name = "cortex_upgrade_test"
    admin = await asyncpg.connect(url)
    await admin.execute(f"DROP DATABASE IF EXISTS {name}")
    await admin.execute(f"CREATE DATABASE {name}")
    await admin.close()
    target = url.rsplit("/", 1)[0] + f"/{name}"

    conn = await asyncpg.connect(target)
    await conn.execute(LEGACY.read_text(encoding="utf-8"))
    await conn.execute("SET search_path TO public")
    await conn.execute(BAD_ROWS)
    await conn.close()

    first = await migrate(target)
    second = await migrate(target)

    conn = await asyncpg.connect(target)
    state = {
        "first": first,
        "second": second,
        "production": [
            row["version"]
            for row in await conn.fetch(
                "SELECT version FROM model_versions WHERE stage = 'production'"
            )
        ],
        "active": [
            (row["version"], row["framework"])
            for row in await conn.fetch(
                "SELECT version, framework FROM model_deployments WHERE is_active"
            )
        ],
        "history": [
            row["feature_value"]
            for row in await conn.fetch("SELECT feature_value FROM feature_values")
        ],
        "running": await conn.fetchval(
            "SELECT COUNT(*) FROM retraining_jobs WHERE status = 'running'"
        ),
    }
    await conn.close()
    admin = await asyncpg.connect(url)
    await admin.execute(f"DROP DATABASE {name}")
    await admin.close()
    return state


def test_upgrade_from_first_release():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL")
    state = asyncio.run(_upgrade(url))
    assert state["first"] == [
        "001_baseline.sql",
        "002_integrity.sql",
        "003_scaling.sql",
    ]
    assert state["history"] == ["2"]
    assert state["second"] == []
    assert len(state["production"]) == 1
    assert state["active"] == [("2", "mock")]
    assert state["running"] == 0

"""Apply pending SQL migrations. Run with: python -m cortex_common.migrate"""

import asyncio
import logging
import os
from pathlib import Path

import asyncpg

logger = logging.getLogger("cortex.migrate")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
LOCK_ID = 4_731_001


async def migrate(dsn: str) -> list[str]:
    """Apply every migration not yet recorded and return their names."""
    conn = await asyncpg.connect(dsn.replace("postgresql+asyncpg://", "postgresql://"))
    applied = []
    try:
        await conn.execute("SELECT pg_advisory_lock($1)", LOCK_ID)
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT NOW())"
        )
        done = {
            row["name"]
            for row in await conn.fetch("SELECT name FROM schema_migrations")
        }
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in done:
                continue
            async with conn.transaction():
                await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute(
                    "INSERT INTO schema_migrations (name) VALUES ($1)", path.name
                )
            applied.append(path.name)
            logger.info("Applied migration %s", path.name)
    finally:
        await conn.close()
    return applied


if __name__ == "__main__":
    logging.basicConfig(level="INFO")
    asyncio.run(migrate(os.environ["DATABASE_URL"]))

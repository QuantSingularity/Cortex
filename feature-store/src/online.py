"""Redis online store.

Each hash field holds {"v": value, "ts": event time in microseconds} so that a
late event can never replace a newer value. A stored time further ahead than
FEATURE_MAX_FUTURE_SECONDS is treated as wrong and may be replaced. Plain JSON
scalars written by earlier releases are still readable.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import redis.asyncio as redis

TTL_SECONDS = int(os.getenv("ONLINE_TTL_SECONDS", str(7 * 86400)))

_WRITE_IF_NEWER = """
local ts = tonumber(ARGV[2])
local latest = tonumber(ARGV[3])
for i = 4, #ARGV, 2 do
  local current = redis.call('HGET', KEYS[1], ARGV[i])
  local newer = true
  if current then
    local ok, decoded = pcall(cjson.decode, current)
    if ok and type(decoded) == 'table' and decoded.ts then
      local stored = tonumber(decoded.ts)
      if stored > ts and stored <= latest then newer = false end
    end
  end
  if newer then redis.call('HSET', KEYS[1], ARGV[i], ARGV[i + 1]) end
end
redis.call('EXPIRE', KEYS[1], ARGV[1])
"""

_client: Optional[redis.Redis] = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(
            os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True
        )
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def latest_allowed() -> datetime:
    """The newest event time accepted, allowing for clock differences."""
    skew = int(os.getenv("FEATURE_MAX_FUTURE_SECONDS", "300"))
    return datetime.now(timezone.utc) + timedelta(seconds=skew)


def online_key(group: str, entity_id: str) -> str:
    return f"cortex:fs:{group}:{entity_id}"


async def write(
    client: redis.Redis,
    group: str,
    entity_id: str,
    features: Dict[str, Any],
    event_time: datetime,
) -> None:
    timestamp = int(event_time.timestamp() * 1_000_000)
    latest = int(latest_allowed().timestamp() * 1_000_000)
    args: List[Any] = [TTL_SECONDS, timestamp, latest]
    for name, value in features.items():
        args += [name, json.dumps({"v": value, "ts": timestamp})]
    await client.eval(_WRITE_IF_NEWER, 1, online_key(group, entity_id), *args)


def decode(raw: str) -> Any:
    value = json.loads(raw)
    if isinstance(value, dict) and value.keys() == {"v", "ts"}:
        return value["v"]
    return value


async def read(client: redis.Redis, group: str, entity_ids: List[str]) -> List[dict]:
    async with client.pipeline(transaction=False) as pipe:
        for entity_id in entity_ids:
            pipe.hgetall(online_key(group, entity_id))
        rows = await pipe.execute()
    return [{name: decode(value) for name, value in row.items()} for row in rows]


async def delete_group(client: redis.Redis, group: str) -> None:
    escaped = "".join(f"\\{c}" if c in "*?[]\\" else c for c in group)
    async for key in client.scan_iter(match=f"cortex:fs:{escaped}:*", count=500):
        await client.delete(key)

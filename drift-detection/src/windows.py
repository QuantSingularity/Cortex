"""Sliding sample windows kept in Redis, so they survive restarts and are shared
by every replica."""

from typing import List, Optional, Tuple

import redis.asyncio as redis

Key = Tuple[str, str, str]

TTL_SECONDS = 7 * 86400
MAX_WINDOWS_KEPT = 10

# Append, and hand the whole window to exactly one caller once it is full.
_ADD = """
redis.call('RPUSH', KEYS[1], ARGV[1])
redis.call('EXPIRE', KEYS[1], ARGV[3])
if redis.call('LLEN', KEYS[1]) >= tonumber(ARGV[2]) then
  local values = redis.call('LRANGE', KEYS[1], 0, -1)
  redis.call('DEL', KEYS[1])
  return values
end
return false
"""


def _name(key: Key) -> str:
    return "cortex:drift:" + ":".join(key)


class RedisWindows:
    def __init__(self, client: redis.Redis, size: int):
        self.client = client
        self.size = size

    async def add(self, key: Key, value: float) -> Optional[List[float]]:
        full = await self.client.eval(
            _ADD, 1, _name(key), value, self.size, TTL_SECONDS
        )
        return [float(v) for v in full] if full else None

    async def restore(self, key: Key, values: List[float]) -> None:
        """Put back a window whose check failed, keeping a bounded backlog."""
        async with self.client.pipeline() as pipe:
            pipe.lpush(_name(key), *reversed(values))
            pipe.ltrim(_name(key), -self.size * MAX_WINDOWS_KEPT, -1)
            pipe.expire(_name(key), TTL_SECONDS)
            await pipe.execute()

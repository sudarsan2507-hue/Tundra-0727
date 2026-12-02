"""Sliding-window rate limiter. Uses Redis when configured, else in-process memory."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

log = logging.getLogger("hostlink.ratelimit")


class RateLimiter:
    def __init__(self, redis_url: str | None = None):
        self._mem: dict[str, deque[float]] = defaultdict(deque)
        self._redis = None
        if redis_url:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(redis_url)
                log.info("rate limiter using redis")
            except Exception:  # pragma: no cover
                log.exception("redis unavailable, falling back to memory rate limiting")

    async def hit(self, key: str, limit: int, window: int) -> bool:
        """Record one event. Returns True if allowed."""
        if self._redis is not None:
            try:
                return await self._hit_redis(key, limit, window)
            except Exception:
                log.warning("redis rate-limit error, using memory", exc_info=True)
        now = time.monotonic()
        q = self._mem[key]
        while q and q[0] <= now - window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    async def _hit_redis(self, key: str, limit: int, window: int) -> bool:
        bucket = int(time.time() // window)
        rkey = f"hl:rl:{key}:{bucket}"
        pipe = self._redis.pipeline()
        pipe.incr(rkey)
        pipe.expire(rkey, window + 1)
        count, _ = await pipe.execute()
        return int(count) <= limit

    def reset(self) -> None:
        self._mem.clear()

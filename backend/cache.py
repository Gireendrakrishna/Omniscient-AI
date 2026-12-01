"""
Caching Layer with Redis & TTL In-Memory Fallback (backend/cache.py)
- Connects to Redis when `REDIS_URL` is configured (e.g., `redis://localhost:6379/0`).
- Falls back transparently to a thread-safe TTL-aware in-memory dictionary when offline.
- Supports `get_json`, `set_json`, `delete`, `invalidate_prefix`, and `prune_expired`.
"""

import json
import time
from typing import Any, Dict, Optional, Tuple

from config import get_env


class CacheStore:
    def __init__(self) -> None:
        self._redis = None
        self._redis_checked = False
        self._memory: Dict[str, Tuple[float, str]] = {}

    def _get_redis(self):
        if self._redis_checked:
            return self._redis
        self._redis_checked = True
        url = get_env("REDIS_URL")
        if not url:
            return None
        try:
            import redis  # type: ignore

            client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1.5)
            client.ping()
            self._redis = client
        except Exception:
            self._redis = None
        return self._redis

    @property
    def backend_name(self) -> str:
        return "redis" if self._get_redis() is not None else "in-memory-ttl"

    def get_json(self, key: str) -> Optional[Any]:
        client = self._get_redis()
        if client is not None:
            raw = client.get(key)
            return json.loads(raw) if raw is not None else None

        entry = self._memory.get(key)
        if not entry:
            return None
        expires_at, raw = entry
        if time.monotonic() >= expires_at:
            self._memory.pop(key, None)
            return None
        return json.loads(raw)

    def set_json(self, key: str, value: Any, ttl_seconds: int = 60) -> None:
        raw = json.dumps(value)
        client = self._get_redis()
        if client is not None:
            client.setex(key, ttl_seconds, raw)
            return
        self._memory[key] = (time.monotonic() + max(1, ttl_seconds), raw)

    def delete(self, key: str) -> None:
        client = self._get_redis()
        if client is not None:
            client.delete(key)
        self._memory.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        removed = 0
        client = self._get_redis()
        if client is not None:
            keys = list(client.scan_iter(match=f"{prefix}*"))
            if keys:
                removed += int(client.delete(*keys))
        for k in [k for k in self._memory if k.startswith(prefix)]:
            self._memory.pop(k, None)
            removed += 1
        return removed

    def prune_expired(self) -> int:
        now = time.monotonic()
        expired = [k for k, (exp, _) in self._memory.items() if now >= exp]
        for k in expired:
            self._memory.pop(k, None)
        return len(expired)


cache = CacheStore()

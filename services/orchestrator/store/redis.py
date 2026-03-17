"""
Redis client for the orchestrator.
Used for: hot cache reads, session state reads/writes.
"""
from __future__ import annotations

from redis.asyncio import Redis


class RedisStore:
    def __init__(self, client: Redis) -> None:
        self._client = client

    @classmethod
    def connect(cls, url: str) -> "RedisStore":
        return cls(Redis.from_url(url, decode_responses=True))

    async def close(self) -> None:
        await self._client.aclose()

    async def get(self, key: str) -> str | None:
        return await self._client.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        await self._client.set(key, value, ex=ex)

    async def get_resource(self, namespace: str, kind: str, name: str) -> str | None:
        key = f"resource:{namespace}:{kind}:{name}"
        return await self._client.get(key)

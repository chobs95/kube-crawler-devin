"""
Session context management. Stored in Redis, keyed by session_id.
Tracks active namespace/workload and last N turns.
"""
from __future__ import annotations

import json

from models.context import SessionContext
from store.redis import RedisStore

_SESSION_TTL = 3600  # 1 hour
_MAX_TURNS_IN_CONTEXT = 3


async def load_session(session_id: str, redis: RedisStore) -> SessionContext:
    """Load session context from Redis. Returns empty context if not found."""
    data = await redis.get(f"session:{session_id}")
    if data:
        return SessionContext(**json.loads(data))
    return SessionContext(session_id=session_id)


async def save_session(
    session: SessionContext,
    redis: RedisStore,
    new_user_message: str | None = None,
    new_assistant_message: str | None = None,
) -> SessionContext:
    """
    Append new turn to session and persist to Redis.
    Trims history to _MAX_TURNS_IN_CONTEXT turns.
    """
    if new_user_message:
        session.recent_turns.append({"role": "user", "content": new_user_message})
    if new_assistant_message:
        session.recent_turns.append({"role": "assistant", "content": new_assistant_message[:500]})

    # Keep only the last N turns
    max_messages = _MAX_TURNS_IN_CONTEXT * 2
    session.recent_turns = session.recent_turns[-max_messages:]

    await redis.set(f"session:{session.session_id}", session.model_dump_json(), ex=_SESSION_TTL)
    return session


async def update_session_target(
    session: SessionContext,
    namespace: str | None,
    workload: str | None,
    kind: str | None,
    redis: RedisStore,
) -> SessionContext:
    """Update the active target in session context after successful resolution."""
    if namespace:
        session.namespace = namespace
    if workload:
        session.workload = workload
    if kind:
        session.kind = kind
    session.turn += 1
    await redis.set(f"session:{session.session_id}", session.model_dump_json(), ex=_SESSION_TTL)
    return session

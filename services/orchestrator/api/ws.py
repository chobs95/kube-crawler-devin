"""
WebSocket handler for the chat frontend.
One WebSocket connection per session. Stateless request handling.
"""
from __future__ import annotations

import uuid

from fastapi import WebSocket, WebSocketDisconnect

from context.builder import build_context
from context.session import load_session, save_session, update_session_target
from llm.client import LLMClient
from store.postgres import PGStore
from store.redis import RedisStore
from tools.logs_excerpt import get_logs_excerpt
from tools.resolve_target import resolve_target

_LOGS_TRIGGERS = frozenset(["logs", "log", "output", "stderr", "stdout", "error message", "exception"])


async def handle_ws(
    websocket: WebSocket,
    pg: PGStore,
    redis: RedisStore,
    llm: LLMClient,
) -> None:
    """Handle a single WebSocket connection lifecycle."""
    await websocket.accept()
    session_id = str(uuid.uuid4().hex)

    try:
        while True:
            message = await websocket.receive_text()
            response = await _process_turn(message, session_id, pg, redis, llm)
            await websocket.send_text(response)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await websocket.send_text(f"An error occurred: {e}")
        except Exception:
            pass


async def _process_turn(
    message: str,
    session_id: str,
    pg: PGStore,
    redis: RedisStore,
    llm: LLMClient,
) -> str:
    """
    Process one user turn:
    1. Load session context
    2. Resolve target
    3. Check if logs are needed
    4. Build context packet
    5. Single LLM call
    6. Save session
    7. Return response
    """
    session = await load_session(session_id, redis)

    # Step 1: resolve target
    target = await resolve_target(message, session, pg)

    # Step 2: check if user wants logs
    wants_logs = any(trigger in message.lower() for trigger in _LOGS_TRIGGERS)
    logs_excerpt = None

    if wants_logs and target.namespace and target.name:
        # Find the most recently crashing pod for this workload
        pod_row = await pg.fetchrow(
            """
            SELECT name FROM resource_state
            WHERE namespace=$1 AND kind='Pod' AND owner_name=$2
              AND (facts->>'waiting_reason') IS NOT NULL
            ORDER BY restart_count DESC LIMIT 1
            """,
            target.namespace, target.name,
        )
        if pod_row:
            logs_excerpt = await get_logs_excerpt(
                namespace=target.namespace,
                pod_name=pod_row["name"],
                previous=True,
            )

    # Step 3: build context
    packet = await build_context(session, target, pg, redis)
    if logs_excerpt:
        packet.logs = logs_excerpt

    # Step 4: LLM call
    response = await llm.diagnose(packet, message)

    # Step 5: update session
    session = await update_session_target(
        session,
        namespace=target.namespace,
        workload=target.name,
        kind=target.kind,
        redis=redis,
    )
    await save_session(session, redis,
                       new_user_message=message,
                       new_assistant_message=response)

    return response

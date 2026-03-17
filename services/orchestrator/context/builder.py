"""
ContextBuilder: assembles a bounded ContextPacket from the tool outputs.

Enforces token budgets at each layer.
The orchestrator calls this before every LLM call.
No LLM calls inside this module.
"""
from __future__ import annotations

import asyncio

from models.context import ContextPacket, SessionContext, TargetResolution
from store.postgres import PGStore
from store.redis import RedisStore
from tools.incident_summary import get_incident_summary
from tools.recent_events import get_recent_events
from tools.related_resources import get_related_resources
from tools.workload_summary import get_workload_summary

# Approximate token caps per layer (conservative estimates)
_MAX_EVENTS = 8
_MAX_EVENT_AGE_MINUTES = 60
_MAX_POD_LIST = 10


async def build_context(
    session: SessionContext,
    target: TargetResolution,
    pg: PGStore,
    redis: RedisStore,
    include_related: bool = False,
) -> ContextPacket:
    """
    Assemble a ContextPacket for the given session and resolved target.
    Runs independent tool calls concurrently to minimise latency.
    Total latency target: <100ms for Layers 1-3.
    """
    packet = ContextPacket(session=session, target=target)

    if not target.namespace or not target.name:
        # Can't look up anything specific — return session context only
        return packet

    ns = target.namespace
    kind = target.kind or "Deployment"
    name = target.name

    # Fetch Layer 2 (operational) + Layer 3 (incident summary) concurrently
    tasks = {
        "workload": get_workload_summary(ns, kind, name, pg, redis),
        "events": get_recent_events(
            ns, kind, name, pg,
            limit=_MAX_EVENTS,
            since_minutes=_MAX_EVENT_AGE_MINUTES,
        ),
        "incident": get_incident_summary(ns, kind, name, pg),
    }
    if include_related:
        tasks["related"] = get_related_resources(ns, kind, name, pg)

    results = await _gather_with_timeout(tasks, timeout=5.0)

    packet.workload = results.get("workload")
    packet.events = results.get("events") or []
    packet.incident = results.get("incident")
    packet.related = results.get("related")

    return packet


async def _gather_with_timeout(
    tasks: dict[str, asyncio.coroutines],
    timeout: float,
) -> dict[str, any]:
    """
    Run all coroutines concurrently with a shared timeout.
    Returns a dict of results. Missing keys indicate timeout or error.
    """
    keys = list(tasks.keys())
    coros = list(tasks.values())
    results = {}
    try:
        done = await asyncio.wait_for(
            asyncio.gather(*coros, return_exceptions=True),
            timeout=timeout,
        )
        for key, result in zip(keys, done):
            if not isinstance(result, Exception):
                results[key] = result
    except asyncio.TimeoutError:
        pass  # Return whatever completed
    return results

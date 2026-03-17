"""
get_workload_summary: Returns replica counts, rollout state, restart counts,
pod health breakdown, and image info for a given workload.

Read path: Redis hot cache → Postgres. Never calls kubectl.
Target latency: <50ms.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from models.context import WorkloadSummary
from store.postgres import PGStore
from store.redis import RedisStore


async def get_workload_summary(
    namespace: str,
    kind: str,
    name: str,
    pg: PGStore,
    redis: RedisStore,
) -> WorkloadSummary | None:
    """
    Return a WorkloadSummary for the given workload.
    Checks Redis cache first; falls back to Postgres if cache miss.
    """
    # Layer 1: Redis hot cache
    cached = await redis.get_resource(namespace, kind, name)
    if cached:
        full_resource = json.loads(cached)
        workload_facts = full_resource.get("facts", {})
    else:
        # Layer 2: Postgres
        row = await pg.fetchrow(
            """
            SELECT facts, image, observed_at
            FROM resource_state
            WHERE namespace=$1 AND kind=$2 AND name=$3
            """,
            namespace, kind, name,
        )
        if not row:
            return None
        workload_facts = row["facts"]

    # Get pod breakdown for this workload
    pod_rows = await pg.fetch(
        """
        SELECT facts, restart_count, phase, ready
        FROM resource_state
        WHERE namespace=$1 AND kind='Pod' AND owner_kind=$2 AND owner_name=$3
        """,
        namespace, kind, name,
    )

    total_restarts = 0
    crashloop_count = 0
    pending_count = 0
    not_ready_count = 0
    waiting_reasons: list[str] = []

    for pod in pod_rows:
        total_restarts += pod["restart_count"] or 0
        facts = pod["facts"] or {}
        waiting_reason = facts.get("waiting_reason", "")
        if waiting_reason:
            waiting_reasons.append(waiting_reason)
            if "CrashLoop" in waiting_reason:
                crashloop_count += 1
        if pod["phase"] == "Pending":
            pending_count += 1
        if not pod["ready"]:
            not_ready_count += 1

    # Calculate rollout age if we have the deployment facts
    rollout_age_minutes = None
    if isinstance(workload_facts, dict):
        # Some observers store a deploy_time or we can use observed_at
        pass  # TODO: track rollout start time in Phase 2

    return WorkloadSummary(
        namespace=namespace,
        kind=kind,
        name=name,
        desired=workload_facts.get("desired"),
        ready=workload_facts.get("ready"),
        updated=workload_facts.get("updated"),
        available=workload_facts.get("available"),
        rollout_progressing=workload_facts.get("rollout_progressing", False),
        paused=workload_facts.get("paused", False),
        image=workload_facts.get("image"),
        rollout_age_minutes=rollout_age_minutes,
        total_restarts=total_restarts,
        crashloop_count=crashloop_count,
        pending_count=pending_count,
        not_ready_count=not_ready_count,
        waiting_reasons=list(set(waiting_reasons)),
    )

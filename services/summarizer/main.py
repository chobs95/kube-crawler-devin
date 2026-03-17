"""
incident-summarizer: Background service that pre-computes workload health summaries.

Runs on a 30-second tick AND on Redis pub/sub change events.
Uses deterministic rules — no LLM calls.
Writes to incident_summaries table.

This decouples expensive "what's wrong" computation from the request path.
The orchestrator reads pre-built summaries instead of computing them on demand.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone

import asyncpg
from redis.asyncio import Redis

from rules import classify_severity, build_summary

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("summarizer")

_TICK_INTERVAL = 30  # seconds
_SUMMARY_TTL = timedelta(minutes=5)
_CHANGE_CHANNEL = "resource.changes"


async def main() -> None:
    pg = await asyncpg.create_pool(os.environ["POSTGRES_DSN"], min_size=1, max_size=5)
    redis = Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379"), decode_responses=True)

    log.info("incident-summarizer starting")

    await asyncio.gather(
        tick_loop(pg),
        change_listener(pg, redis),
    )


async def tick_loop(pg: asyncpg.Pool) -> None:
    """Periodically recompute summaries for all degraded workloads."""
    while True:
        try:
            await recompute_all(pg)
        except Exception as e:
            log.error("tick_loop error: %s", e)
        await asyncio.sleep(_TICK_INTERVAL)


async def change_listener(pg: asyncpg.Pool, redis: Redis) -> None:
    """Listen for resource change events and recompute affected workload summaries."""
    pubsub = redis.pubsub()
    await pubsub.subscribe(_CHANGE_CHANNEL)
    async for message in pubsub.listen():
        if message["type"] != "message":
            continue
        try:
            event = json.loads(message["data"])
            await recompute_workload(
                pg,
                namespace=event.get("namespace"),
                kind=event.get("kind"),
                name=event.get("name"),
            )
        except Exception as e:
            log.warning("change_listener error: %s", e)


async def recompute_all(pg: asyncpg.Pool) -> None:
    """Recompute summaries for all Deployments (StatefulSets in Phase 2)."""
    rows = await pg.fetch(
        "SELECT namespace, kind, name FROM resource_state WHERE kind IN ('Deployment') ORDER BY namespace, name"
    )
    for row in rows:
        await recompute_workload(pg, row["namespace"], row["kind"], row["name"])


async def recompute_workload(
    pg: asyncpg.Pool,
    namespace: str | None,
    kind: str | None,
    name: str | None,
) -> None:
    """Recompute and persist the incident summary for one workload."""
    if not namespace or not name or kind not in ("Deployment", "StatefulSet", "Job"):
        return

    # Fetch workload state
    workload = await pg.fetchrow(
        "SELECT facts FROM resource_state WHERE namespace=$1 AND kind=$2 AND name=$3",
        namespace, kind, name,
    )
    if not workload:
        return

    # Fetch pod states for this workload
    pods = await pg.fetch(
        """
        SELECT phase, ready, restart_count, facts
        FROM resource_state
        WHERE namespace=$1 AND kind='Pod' AND owner_kind=$2 AND owner_name=$3
        """,
        namespace, kind, name,
    )

    # Fetch recent warning events
    events = await pg.fetch(
        """
        SELECT reason, message, count, severity
        FROM event_timeline
        WHERE namespace=$1 AND (involved_kind=$2 AND involved_name=$3
              OR (involved_kind='Pod' AND involved_name LIKE $4))
          AND last_time > NOW() - INTERVAL '1 hour'
          AND severity IN ('Warning', 'Critical')
        ORDER BY last_time DESC LIMIT 10
        """,
        namespace, kind, name, f"{name}-%",
    )

    summary = build_summary(workload["facts"], list(pods), list(events))
    severity = classify_severity(summary)

    now = datetime.now(timezone.utc)
    expires = now + _SUMMARY_TTL

    await pg.execute(
        """
        INSERT INTO incident_summaries (namespace, workload_kind, workload_name, severity, summary, computed_at, expires_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
        ON CONFLICT (namespace, workload_kind, workload_name) DO UPDATE SET
            severity    = EXCLUDED.severity,
            summary     = EXCLUDED.summary,
            computed_at = EXCLUDED.computed_at,
            expires_at  = EXCLUDED.expires_at
        """,
        namespace, kind, name, severity, json.dumps(summary), now, expires,
    )


if __name__ == "__main__":
    asyncio.run(main())

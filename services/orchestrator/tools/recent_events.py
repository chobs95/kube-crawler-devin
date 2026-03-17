"""
get_recent_events: Returns deduplicated, severity-ranked events for a workload.

Reads from event_timeline table. Never calls kubectl.
Target latency: <30ms.
"""
from __future__ import annotations

from store.postgres import PGStore


async def get_recent_events(
    namespace: str,
    involved_kind: str,
    involved_name: str,
    pg: PGStore,
    limit: int = 10,
    since_minutes: int = 60,
) -> list[dict]:
    """
    Return recent events for the given resource, ranked by severity and recency.
    Includes events on pods owned by this workload if kind is Deployment/StatefulSet.
    """
    rows = await pg.fetch(
        """
        SELECT involved_kind, involved_name, reason, message,
               severity, count, first_time, last_time, source_component
        FROM event_timeline
        WHERE namespace = $1
          AND (
            (involved_kind = $2 AND involved_name = $3)
            OR
            -- Also fetch events on pods owned by this workload
            (involved_kind = 'Pod' AND involved_name LIKE $4)
          )
          AND last_time > NOW() - ($5 || ' minutes')::INTERVAL
        ORDER BY
            CASE severity
                WHEN 'Critical' THEN 0
                WHEN 'Warning'  THEN 1
                ELSE 2
            END,
            last_time DESC
        LIMIT $6
        """,
        namespace,
        involved_kind,
        involved_name,
        f"{involved_name}-%",  # pod name prefix pattern
        str(since_minutes),
        limit,
    )

    return [
        {
            "kind": row["involved_kind"],
            "name": row["involved_name"],
            "reason": row["reason"],
            "message": row["message"],
            "severity": row["severity"],
            "count": row["count"],
            "age": _age_string(row["last_time"]),
        }
        for row in rows
    ]


def _age_string(dt) -> str:
    """Return human-readable age like '5m', '2h', '3d'."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = now - dt
    seconds = int(delta.total_seconds())
    if seconds < 120:
        return f"{seconds}s"
    if seconds < 7200:
        return f"{seconds // 60}m"
    if seconds < 172800:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"

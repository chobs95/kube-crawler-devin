"""
get_incident_summary: Returns a pre-computed incident summary for a workload.

Written by incident-summarizer. Read-only here.
Returns None if no summary exists or summary has expired.
Target latency: <20ms.
"""
from __future__ import annotations

from datetime import datetime, timezone

from store.postgres import PGStore


async def get_incident_summary(
    namespace: str,
    workload_kind: str,
    workload_name: str,
    pg: PGStore,
) -> dict | None:
    """
    Return the pre-computed incident summary if it exists and is not expired.
    Returns None if no summary available (orchestrator falls back to raw tools).
    """
    row = await pg.fetchrow(
        """
        SELECT severity, summary, computed_at, expires_at
        FROM incident_summaries
        WHERE namespace=$1 AND workload_kind=$2 AND workload_name=$3
        """,
        namespace, workload_kind, workload_name,
    )

    if not row:
        return None

    # Discard stale summaries
    expires_at = row["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        return None

    return {
        "severity": row["severity"],
        "computed_at": row["computed_at"].isoformat(),
        **row["summary"],
    }

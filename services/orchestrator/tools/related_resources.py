"""
get_related_resources: Returns owner chain, child pods, related services, HPA/PDB.
All from resource_state. No live cluster calls.
Target latency: <50ms.
"""
from __future__ import annotations

from models.context import RelatedResources
from store.postgres import PGStore


async def get_related_resources(
    namespace: str,
    kind: str,
    name: str,
    pg: PGStore,
) -> RelatedResources:
    """Return owner and child relationships from the state store."""

    # Get the resource itself to find its owner
    resource_row = await pg.fetchrow(
        """
        SELECT owner_kind, owner_name FROM resource_state
        WHERE namespace=$1 AND kind=$2 AND name=$3
        """,
        namespace, kind, name,
    )

    owner_kind = None
    owner_name = None
    if resource_row:
        owner_kind = resource_row["owner_kind"]
        owner_name = resource_row["owner_name"]

    # Get child pods
    pod_rows = await pg.fetch(
        """
        SELECT name, phase, ready, restart_count, facts->>'waiting_reason' as waiting_reason
        FROM resource_state
        WHERE namespace=$1 AND kind='Pod' AND owner_kind=$2 AND owner_name=$3
        ORDER BY restart_count DESC
        LIMIT 20
        """,
        namespace, kind, name,
    )

    pods = [
        {
            "name": r["name"],
            "phase": r["phase"],
            "ready": r["ready"],
            "restarts": r["restart_count"],
            "waiting_reason": r["waiting_reason"],
        }
        for r in pod_rows
    ]

    # Services are stored in Phase 2 — placeholder for now
    services: list[str] = []

    return RelatedResources(
        owner_kind=owner_kind,
        owner_name=owner_name,
        pods=pods,
        services=services,
    )

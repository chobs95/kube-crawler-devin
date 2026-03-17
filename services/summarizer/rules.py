"""
Deterministic rules for incident classification and summary building.
No LLM calls. Fast and predictable.
"""
from __future__ import annotations


def build_summary(
    workload_facts: dict,
    pods: list[dict],
    events: list[dict],
) -> dict:
    """Build a structured summary dict from raw facts. Pure function."""
    crashloop = sum(
        1 for p in pods
        if (p.get("facts") or {}).get("waiting_reason", "").startswith("CrashLoop")
    )
    pending = sum(1 for p in pods if p.get("phase") == "Pending")
    not_ready = sum(1 for p in pods if not p.get("ready", False))
    total_restarts = sum(p.get("restart_count") or 0 for p in pods)

    warning_reasons = [e["reason"] for e in events if e.get("severity") in ("Warning", "Critical")]

    return {
        "desired": workload_facts.get("desired"),
        "ready": workload_facts.get("ready"),
        "updated": workload_facts.get("updated"),
        "image": workload_facts.get("image"),
        "rollout_progressing": workload_facts.get("rollout_progressing", False),
        "paused": workload_facts.get("paused", False),
        "pod_counts": {
            "total": len(pods),
            "crashloop": crashloop,
            "pending": pending,
            "not_ready": not_ready,
            "total_restarts": total_restarts,
        },
        "warning_reasons": list(dict.fromkeys(warning_reasons)),  # deduplicated, ordered
    }


def classify_severity(summary: dict) -> str:
    """Classify overall workload severity as ok | degraded | critical."""
    counts = summary.get("pod_counts", {})
    desired = summary.get("desired") or 0

    if counts.get("crashloop", 0) > 0:
        return "critical"
    if desired > 0 and (summary.get("ready") or 0) == 0:
        return "critical"
    if counts.get("not_ready", 0) > 0:
        return "degraded"
    if summary.get("rollout_progressing"):
        return "degraded"
    if any(r in ("BackOff", "OOMKilling", "Evicted") for r in summary.get("warning_reasons", [])):
        return "degraded"
    return "ok"

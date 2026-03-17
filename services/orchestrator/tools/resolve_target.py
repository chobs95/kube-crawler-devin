"""
resolve_target: Extract namespace/workload/kind from user message + session context.

Strategy (fast path first):
1. Regex patterns for "in namespace X", "deployment Y", "pod Z"
2. Known-workload lookup: does the word appear in resource_state?
3. Fall back to session context if message is ambiguous
4. LLM classification only if all above fail (rare, expensive, skipped in Phase 1)

This must be fast (<50ms). It does NOT call the LLM.
"""
from __future__ import annotations

import re

from models.context import SessionContext, TargetResolution
from store.postgres import PGStore

# Regex patterns for common phrasings
_NS_PATTERNS = [
    re.compile(r"\bin namespace[:\s]+([a-z0-9-]+)", re.I),
    re.compile(r"\b(?:ns|namespace)[:\s/]+([a-z0-9-]+)", re.I),
    re.compile(r"\b([a-z0-9-]+)\s+namespace\b", re.I),
]
_KIND_PATTERNS = [
    (re.compile(r"\b(deployment)[s]?\s+([a-z0-9-]+)", re.I), "Deployment"),
    (re.compile(r"\b(statefulset)[s]?\s+([a-z0-9-]+)", re.I), "StatefulSet"),
    (re.compile(r"\b(pod)[s]?\s+([a-z0-9-]+)", re.I), "Pod"),
    (re.compile(r"\b(job)[s]?\s+([a-z0-9-]+)", re.I), "Job"),
    (re.compile(r"\b(cronjob)[s]?\s+([a-z0-9-]+)", re.I), "CronJob"),
    (re.compile(r"\b(service)[s]?\s+([a-z0-9-]+)", re.I), "Service"),
]


async def resolve_target(
    message: str,
    session: SessionContext,
    pg: PGStore,
) -> TargetResolution:
    """
    Resolve the target namespace/kind/name from user message and session.
    Returns TargetResolution with confidence score.
    """
    namespace = _extract_namespace(message)
    kind = None
    name = None
    confidence = 0.0
    source = "unknown"

    # Try explicit kind+name patterns
    for pattern, k in _KIND_PATTERNS:
        m = pattern.search(message)
        if m:
            kind = k
            name = m.group(2)
            confidence = 0.9
            source = "message"
            break

    # If we got a name but no namespace, try DB lookup
    if name and not namespace:
        ns = await _lookup_namespace(name, kind, pg)
        if ns:
            namespace = ns
            confidence = min(confidence + 0.05, 1.0)

    # Fall back to session context for missing pieces
    if not namespace and session.namespace:
        namespace = session.namespace
        confidence = min(confidence, 0.7)
        source = source if source != "unknown" else "session"

    if not kind and session.kind:
        kind = session.kind
        source = source if source != "unknown" else "session"

    if not name and session.workload:
        name = session.workload
        confidence = 0.6
        source = "session"

    # Last resort: extract any word that looks like a workload name
    if not name:
        guessed = _guess_workload_name(message)
        if guessed:
            ns = await _lookup_namespace(guessed, kind, pg)
            if ns:
                name = guessed
                namespace = ns
                kind = kind or "Deployment"
                confidence = 0.5
                source = "inferred"

    return TargetResolution(
        namespace=namespace,
        kind=kind,
        name=name,
        confidence=confidence,
        source=source,
    )


def _extract_namespace(message: str) -> str | None:
    for pattern in _NS_PATTERNS:
        m = pattern.search(message)
        if m:
            return m.group(1).lower()
    return None


def _guess_workload_name(message: str) -> str | None:
    """Extract a token that looks like a k8s name (lowercase, may have hyphens)."""
    tokens = re.findall(r"\b[a-z][a-z0-9-]{2,}\b", message)
    stopwords = {"why", "are", "the", "my", "pod", "pods", "deployment",
                 "service", "what", "show", "logs", "how", "is", "was",
                 "has", "not", "and", "for", "can", "you", "tell", "me",
                 "all", "any", "this", "that", "its", "been", "have",
                 "failing", "crashing", "down", "broken", "unhealthy",
                 "running", "getting", "error", "errors", "issue", "issues",
                 "problem", "problems", "wrong", "bad", "failed", "stuck"}
    for token in tokens:
        if token not in stopwords:
            return token
    return None


async def _lookup_namespace(name: str, kind: str | None, pg: PGStore) -> str | None:
    """Check if a name exists in resource_state and return its namespace."""
    row = await pg.fetchrow(
        """
        SELECT namespace FROM resource_state
        WHERE name = $1 AND ($2::text IS NULL OR kind = $2)
        LIMIT 1
        """,
        name, kind,
    )
    return row["namespace"] if row else None

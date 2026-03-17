"""
Context models used to assemble the LLM input packet.
These are ephemeral — built per request and never persisted as-is.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class SessionContext(BaseModel):
    session_id: str
    turn: int = 0
    namespace: str | None = None
    workload: str | None = None
    kind: str | None = None
    recent_turns: list[dict[str, str]] = Field(default_factory=list)


class TargetResolution(BaseModel):
    namespace: str | None = None
    kind: str | None = None
    name: str | None = None
    confidence: float = 0.0
    source: str = "unknown"  # message | session | inferred


class WorkloadSummary(BaseModel):
    namespace: str
    kind: str
    name: str
    desired: int | None = None
    ready: int | None = None
    updated: int | None = None
    available: int | None = None
    rollout_progressing: bool = False
    paused: bool = False
    image: str | None = None
    rollout_age_minutes: int | None = None
    total_restarts: int = 0
    crashloop_count: int = 0
    pending_count: int = 0
    not_ready_count: int = 0
    waiting_reasons: list[str] = Field(default_factory=list)


class RelatedResources(BaseModel):
    owner_kind: str | None = None
    owner_name: str | None = None
    pods: list[dict] = Field(default_factory=list)
    services: list[str] = Field(default_factory=list)
    hpa: str | None = None
    pdb: str | None = None


class LogsExcerpt(BaseModel):
    pod_name: str
    container: str | None = None
    lines: str
    truncated: bool = False
    previous: bool = False


class RemediationProposal(BaseModel):
    likely_causes: list[str]
    next_checks: list[str]
    suggested_actions: list[str] = Field(default_factory=list)  # human-reviewed, never auto-executed
    confidence: str  # high | medium | low


class ContextPacket(BaseModel):
    """Assembled context passed to the LLM. Bounded and structured."""
    session: SessionContext
    target: TargetResolution | None = None
    workload: WorkloadSummary | None = None
    events: list[dict] = Field(default_factory=list)
    incident: dict | None = None           # from incident_summaries if available
    history: dict | None = None            # optional Layer 3
    logs: LogsExcerpt | None = None        # optional Layer 4, explicit only
    related: RelatedResources | None = None

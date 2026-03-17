"""
Pydantic models mirroring the Postgres schema.
These are read-side models used by the orchestrator tools.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ResourceState(BaseModel):
    namespace: str
    kind: str
    name: str
    uid: str
    resource_version: str | None = None
    phase: str | None = None
    ready: bool = False
    healthy: bool = False
    restart_count: int = 0
    image: str | None = None
    owner_kind: str | None = None
    owner_name: str | None = None
    node_name: str | None = None
    facts: dict[str, Any] = Field(default_factory=dict)
    observed_at: datetime


class EventSummary(BaseModel):
    namespace: str
    involved_kind: str
    involved_name: str
    reason: str
    message: str
    severity: str  # Normal | Warning | Critical
    count: int
    first_time: datetime | None = None
    last_time: datetime


class IncidentSummary(BaseModel):
    namespace: str
    workload_kind: str
    workload_name: str
    severity: str  # ok | degraded | critical
    summary: dict[str, Any]
    computed_at: datetime
    expires_at: datetime


class NodeState(BaseModel):
    name: str
    ready: bool
    schedulable: bool
    pressure_memory: bool = False
    pressure_disk: bool = False
    pressure_pid: bool = False
    taints: list[dict[str, str]] = Field(default_factory=list)
    capacity: dict[str, str] = Field(default_factory=dict)
    allocatable: dict[str, str] = Field(default_factory=dict)
    observed_at: datetime

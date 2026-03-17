# Kube-Crawler Architecture

## Overview

This document describes the architecture of the Kubernetes monitoring and diagnosis platform.

**Current state (before this redesign):**
- Single Python agent that receives chat messages
- Agent calls LLM, which emits `kubectl` commands inline
- Agent executes kubectl, feeds output back to LLM
- Everything happens at request time: live polling on every question
- No state, no precomputed summaries, no context management
- Result: timeouts, poor context, hallucinated or stale answers

**Target state:**
- Always-on observer that continuously normalizes cluster state into Postgres
- Hot cache (Redis) for fast retrieval at query time
- Structured context builder that assembles compact incident packets
- Single LLM orchestrator that reasons over pre-fetched context, not raw cluster
- Multi-agent is NOT introduced initially; specialist agents are reserved for Phase 3

---

## Why Not Multi-Agent From Day One?

The current problem is not "not enough agents." It is:
1. No precomputed state — every request does live polling
2. No context management — raw kubectl output dumped into prompt
3. No query narrowing — broad scans instead of targeted lookups
4. No time budgets — serial tool calls with no ceiling

These are engineering problems, not agent topology problems. Solving them with a
single orchestrator + pre-built state store will fix timeouts and context quality.
Specialist agents add routing overhead and failure modes. Only introduce them in
Phase 3 when query complexity genuinely exceeds what a single orchestrator can handle.

---

## Services

```
┌─────────────────────────────────────────────────────────────┐
│                        Kubernetes Cluster                    │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐  │
│  │              kube-observer  (Go)                     │  │
│  │                                                      │  │
│  │  Watches: Pods, Deployments, ReplicaSets,            │  │
│  │           StatefulSets, Jobs, CronJobs, Nodes,       │  │
│  │           Events, Namespaces, PVCs                   │  │
│  │                                                      │  │
│  │  Normalizes raw objects → compact facts              │  │
│  │  Writes to Postgres (state + event timeline)         │  │
│  │  Publishes change events to Redis pub/sub            │  │
│  └───────────────────────┬──────────────────────────────┘  │
│                           │ writes                          │
└───────────────────────────┼─────────────────────────────────┘
                            │
              ┌─────────────▼──────────────┐
              │        Postgres             │
              │                             │
              │  resource_state             │
              │  event_timeline             │
              │  incident_summaries         │
              │  conversations              │
              └──────┬──────────┬──────────┘
                     │          │
         ┌───────────▼──┐  ┌───▼──────────────────┐
         │    Redis      │  │  incident-summarizer  │
         │               │  │  (Python)             │
         │  hot cache    │  │                       │
         │  session ctx  │  │  Reads recent events  │
         │  pub/sub      │  │  Generates summaries  │
         └───────┬───────┘  │  Writes back to PG    │
                 │           └───────────────────────┘
                 │
         ┌───────▼────────────────────────────────────┐
         │       chat-orchestrator  (Python)           │
         │                                             │
         │  WebSocket / HTTP from frontend             │
         │  Intent classification                      │
         │  Target resolution                          │
         │  Context assembly (layered, bounded)        │
         │  LLM call with compact incident packet      │
         │  Response streaming back to frontend        │
         └───────────────────────┬─────────────────────┘
                                 │ WebSocket
         ┌───────────────────────▼─────────────────────┐
         │       chatbot frontend  (static HTML/JS)     │
         └──────────────────────────────────────────────┘
```

### kube-observer (Go)

**Language:** Go
**Rationale:** `controller-runtime` and `client-go` are the de-facto standard for
Kubernetes watch/informer patterns. Go's goroutines handle concurrent resource
watches efficiently with low memory. This is a long-running daemon, not a scripted
tool.

**Responsibilities:**
- Run informers for each resource type
- On ADD/UPDATE/DELETE events: normalize the object into a compact fact struct
- Upsert into `resource_state` table in Postgres
- Insert into `event_timeline` table on meaningful changes
- Publish lightweight change notification to Redis channel `resource.changes`
- Expose `/healthz` and `/readyz` endpoints
- Read-only RBAC only

**Does NOT:**
- Run LLM calls
- Respond to user queries
- Perform broad namespace scans at request time

---

### incident-summarizer (Python)

**Language:** Python
**Trigger:** Periodic (every 30s) + Redis pub/sub on `resource.changes`

**Responsibilities:**
- Poll Postgres for workloads with degraded health
- Generate terse structured summaries (not prose) per workload
- Detect: CrashLoopBackOff, ImagePullBackOff, pending pods, stalled rollouts,
  OOMKills, node pressure
- Write summaries to `incident_summaries` table
- Mark summaries with TTL so stale ones expire

**Does NOT:**
- Call LLM for summary generation (uses deterministic rules, fast)
- Talk to users
- Block on slow queries

---

### chat-orchestrator (Python)

**Language:** Python
**Rationale:** Existing codebase is Python. Better LLM tooling. Easier async.

**Responsibilities:**
- Accept WebSocket connections from chatbot frontend
- Classify user intent (health query, incident investigation, deployment status, log drill-down)
- Resolve target (namespace, workload, resource kind) from message + session context
- Assemble layered context packet from Postgres + Redis (NOT from live kubectl)
- Call LLM with bounded context
- Stream response back to frontend
- Update session context in Redis

**Does NOT:**
- Execute kubectl directly (except as explicit drill-down, Phase 2+)
- Scan whole cluster at query time
- Call LLM multiple times for simple queries
- Pass raw YAML or raw kubectl output to LLM by default

---

## Context Management

Context is assembled in four layers. Each layer is added only if relevant and within budget.

### Layer 1 — Session Context (always included, tiny)
```json
{
  "turn": 3,
  "namespace": "production",
  "workload": "checkout",
  "kind": "Deployment",
  "recent_turns": [
    {"role": "user", "content": "why are pods crashing?"},
    {"role": "assistant", "content": "Three pods are in CrashLoopBackOff..."}
  ]
}
```
Budget: ~500 tokens. Stored in Redis per session.

### Layer 2 — Operational Context (always included for workload queries)
```json
{
  "deployment": {
    "desired": 6, "ready": 2, "updated": 6,
    "rollout_progressing": false, "paused": false,
    "image": "checkout:v1.4.2", "age_minutes": 12
  },
  "pods": {
    "running": 2, "crashloop": 3, "pending": 1,
    "restart_counts": [14, 12, 11, 0, 0, 0],
    "waiting_reasons": ["CrashLoopBackOff", "CrashLoopBackOff", "CrashLoopBackOff"]
  },
  "events": [
    {"reason": "BackOff", "message": "Back-off restarting failed container", "count": 47, "age": "8m"},
    {"reason": "Readiness", "message": "Readiness probe failed: HTTP 500", "count": 12, "age": "10m"}
  ]
}
```
Budget: ~800 tokens. Read from Redis hot cache or Postgres.

### Layer 3 — Historical Context (added when available, optional)
```json
{
  "similar_incidents": [
    {"date": "2025-11-02", "cause": "OOMKill after v1.4.0 deploy", "resolution": "memory limit raised"}
  ],
  "rollout_history": [
    {"image": "checkout:v1.4.1", "deployed": "3d ago", "result": "success"},
    {"image": "checkout:v1.4.2", "deployed": "12m ago", "result": "degraded"}
  ],
  "restart_trend": "stable before today, spike after current deploy"
}
```
Budget: ~400 tokens. Read from Postgres incident_summaries.

### Layer 4 — Raw Drill-Down Context (only on explicit request)
```json
{
  "log_excerpt": "2025-12-01T10:14:22Z ERROR: database connection refused\n...",
  "event_raw": "Warning BackOff 47x checkout-7d9b-xk2p9: Back-off restarting failed container"
}
```
Budget: ~600 tokens max. Read from live kubectl or stored excerpts.
Only included when user asks "show me logs" or "what's the exact error".

### Context Budget Enforcement
Total context target: ≤ 3000 tokens for the structured payload.
LLM system prompt: ~300 tokens (static).
Conversation history: last 3 turns only, ~600 tokens.
Total target: ≤ 4000 tokens per LLM call (well within context window, fast).

---

## Data Model

### resource_state
Primary normalized state per resource. Upserted by observer on every change.
```sql
CREATE TABLE resource_state (
    id              BIGSERIAL PRIMARY KEY,
    namespace       TEXT NOT NULL,
    kind            TEXT NOT NULL,       -- Pod, Deployment, Node, etc.
    name            TEXT NOT NULL,
    uid             TEXT NOT NULL,
    resource_version TEXT,
    phase           TEXT,               -- Running, Pending, Failed, etc.
    ready           BOOLEAN,
    healthy         BOOLEAN,
    restart_count   INT DEFAULT 0,
    image           TEXT,               -- primary container image
    owner_kind      TEXT,               -- Deployment, StatefulSet, Job, etc.
    owner_name      TEXT,
    node_name       TEXT,
    facts           JSONB NOT NULL,     -- full normalized fact bag
    observed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(namespace, kind, name)
);

CREATE INDEX idx_rs_namespace_kind ON resource_state(namespace, kind);
CREATE INDEX idx_rs_owner ON resource_state(owner_kind, owner_name, namespace);
CREATE INDEX idx_rs_healthy ON resource_state(healthy) WHERE healthy = false;
```

### event_timeline
Kubernetes events, deduplicated and enriched.
```sql
CREATE TABLE event_timeline (
    id              BIGSERIAL PRIMARY KEY,
    namespace       TEXT NOT NULL,
    involved_kind   TEXT NOT NULL,
    involved_name   TEXT NOT NULL,
    reason          TEXT NOT NULL,
    message         TEXT NOT NULL,
    severity        TEXT NOT NULL,      -- Normal, Warning, Critical
    count           INT DEFAULT 1,
    first_time      TIMESTAMPTZ,
    last_time       TIMESTAMPTZ NOT NULL,
    source_component TEXT,
    UNIQUE(namespace, involved_kind, involved_name, reason, message)
);

CREATE INDEX idx_et_involved ON event_timeline(namespace, involved_kind, involved_name);
CREATE INDEX idx_et_severity ON event_timeline(severity, last_time DESC);
CREATE INDEX idx_et_last_time ON event_timeline(last_time DESC);
```

### incident_summaries
Pre-computed health summaries per workload, written by summarizer.
```sql
CREATE TABLE incident_summaries (
    id              BIGSERIAL PRIMARY KEY,
    namespace       TEXT NOT NULL,
    workload_kind   TEXT NOT NULL,
    workload_name   TEXT NOT NULL,
    severity        TEXT NOT NULL,      -- ok, degraded, critical
    summary         JSONB NOT NULL,     -- structured summary packet
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL,
    UNIQUE(namespace, workload_kind, workload_name)
);

CREATE INDEX idx_is_severity ON incident_summaries(severity) WHERE severity != 'ok';
CREATE INDEX idx_is_ns ON incident_summaries(namespace);
```

### conversations
Session and conversation history.
```sql
CREATE TABLE conversations (
    id              BIGSERIAL PRIMARY KEY,
    session_id      TEXT NOT NULL,
    turn            INT NOT NULL,
    role            TEXT NOT NULL,      -- user, assistant, system
    content         TEXT NOT NULL,
    namespace       TEXT,               -- resolved context at this turn
    workload        TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_conv_session ON conversations(session_id, turn);
```

### node_state
Node health, separate from resource_state for query efficiency.
```sql
CREATE TABLE node_state (
    id              BIGSERIAL PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    ready           BOOLEAN NOT NULL,
    schedulable     BOOLEAN NOT NULL,
    pressure_memory BOOLEAN DEFAULT FALSE,
    pressure_disk   BOOLEAN DEFAULT FALSE,
    pressure_pid    BOOLEAN DEFAULT FALSE,
    taints          JSONB,
    capacity        JSONB,
    allocatable     JSONB,
    observed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## Tool Contracts

All tools are Python async functions called by the orchestrator.
They read from Postgres/Redis only. They do NOT call kubectl at request time
(except get_logs_excerpt which is explicitly a drill-down tool).

### resolve_target
```python
async def resolve_target(
    message: str,
    session_context: SessionContext
) -> TargetResolution:
    """
    Extract namespace/workload/kind from user message + session context.
    Uses LLM classification OR simple regex/keyword matching for common patterns.
    Falls back to session context if message is ambiguous (e.g. "why?" after discussing checkout).
    """
```
Output:
```json
{
  "namespace": "production",
  "kind": "Deployment",
  "name": "checkout",
  "confidence": 0.95,
  "source": "message"  // "message" | "session" | "inferred"
}
```

### get_workload_summary
```python
async def get_workload_summary(
    namespace: str,
    kind: str,
    name: str
) -> WorkloadSummary:
    """
    Read from Redis hot cache first, fallback to Postgres.
    Returns replica counts, rollout state, restart counts, images, readiness.
    Max latency target: 50ms.
    """
```

### get_recent_events
```python
async def get_recent_events(
    namespace: str,
    involved_kind: str,
    involved_name: str,
    limit: int = 10,
    since_minutes: int = 60
) -> list[EventSummary]:
    """
    Read from event_timeline table.
    Returns deduplicated, severity-ranked events.
    Max latency target: 30ms.
    """
```

### get_incident_summary
```python
async def get_incident_summary(
    namespace: str,
    workload_kind: str,
    workload_name: str
) -> IncidentSummary | None:
    """
    Read pre-computed summary from incident_summaries table.
    If not found or expired, return None (orchestrator falls back to workload_summary + events).
    Max latency target: 20ms.
    """
```

### get_related_resources
```python
async def get_related_resources(
    namespace: str,
    kind: str,
    name: str
) -> RelatedResources:
    """
    Return owner chain, child pods, services selecting these pods, HPA/PDB if present.
    All from resource_state table.
    Max latency target: 50ms.
    """
```

### get_logs_excerpt
```python
async def get_logs_excerpt(
    namespace: str,
    pod_name: str,
    container: str | None = None,
    tail_lines: int = 50,
    previous: bool = False
) -> LogsExcerpt:
    """
    ONLY called on explicit user request for logs.
    Calls kubectl logs with --tail limit and timeout.
    Hard cap: 2000 chars. Timeout: 10s.
    Returns excerpt with truncation indicator if capped.
    """
```

### propose_remediation
```python
async def propose_remediation(
    incident_packet: dict
) -> RemediationProposal:
    """
    Called by orchestrator as the final LLM step.
    Input: assembled context packet.
    Output: structured proposal with ranked causes, next checks, optional actions.
    Actions are suggestions only — never executed without explicit user approval.
    """
```

---

## Query Lifecycle

### Example: "why are my checkout pods crashing?"

```
1. WebSocket message arrives at chat-orchestrator
   Input: "why are my checkout pods crashing?"
   Session: { namespace: "production", turn: 1 }

2. resolve_target(message, session)
   → { namespace: "production", kind: "Deployment", name: "checkout", confidence: 0.92 }
   Latency: ~10ms (regex + session lookup)

3. get_incident_summary("production", "Deployment", "checkout")
   → Hit: summary from 45s ago, severity: "critical"
   Latency: ~15ms (Postgres index lookup)

4. get_workload_summary("production", "Deployment", "checkout")
   → { desired: 6, ready: 2, crashloop_pods: 3, ... }
   Latency: ~20ms (Redis cache hit)

5. get_recent_events("production", "Pod", "checkout-*", since_minutes=30)
   → [BackOff x47, ReadinessFailed x12, ...]
   Latency: ~25ms (Postgres index lookup)

6. Assemble context packet
   Layer 1 (session): ~200 tokens
   Layer 2 (operational): ~600 tokens
   Layer 3 (historical, if available): ~300 tokens
   Total: ~1100 tokens + system prompt

7. LLM call with compact packet
   Model: configured model
   Max tokens: 800 (response)
   Timeout: 15s hard limit

8. Stream response back via WebSocket
   "Three of your six checkout pods are in CrashLoopBackOff since the v1.4.2
    image was deployed 12 minutes ago. The readiness probe is returning HTTP 500,
    suggesting an application startup failure. Likely causes: ..."

9. Update session context in Redis
   { namespace: "production", workload: "checkout", turn: 2 }

Total wall time target: < 3s (vs current 30s+ timeouts)
```

---

## Timeout Mitigation Strategy

| Cause | Mitigation |
|-------|-----------|
| Live cluster polling at request time | Observer pre-populates state; orchestrator reads DB only |
| Broad namespace scans | Target resolution narrows to specific workload before any query |
| Serial kubectl calls (8 turns) | Eliminated: single LLM call with pre-assembled context |
| Excessive raw context | Layered context with token budgets; raw data only on explicit request |
| LLM cold start / slow model | Hard timeout per step: 15s LLM, 10s kubectl (drill-down only) |
| No precomputed summaries | incident-summarizer runs continuously, results cached in Postgres |
| Reconnection storms | Observer uses exponential backoff + jitter on reconnect |
| Postgres slow queries | Targeted indexes; hot cache for frequently read workloads |
| Large log dumps | get_logs_excerpt has 2000 char hard cap, 10s timeout |

---

## Deployment Topology

```
kube-crawler namespace:
  kube-observer          (Go, 1 replica, read-only SA)
  incident-summarizer    (Python, 1 replica, no cluster access)
  chat-orchestrator      (Python, 1-3 replicas, no cluster access)
  chatbot                (nginx static, 1-2 replicas)
  postgres               (StatefulSet or external managed PG)
  redis                  (Deployment or external managed Redis)
```

RBAC:
- `kube-observer-sa`: ClusterRole with get/list/watch on target resources. NO write.
- `chat-orchestrator-sa`: No cluster access. Reads from Postgres/Redis only.
- `incident-summarizer-sa`: No cluster access. Reads from Postgres only.
- Action executor (Phase 4 only): Separate SA, separate deployment, explicit audit log.

---

## Phased Implementation

### Phase 1 — Foundation (build this first)
- kube-observer: watches Pods, Deployments, Nodes, Events
- Postgres with resource_state, event_timeline tables
- Redis hot cache
- chat-orchestrator: replaces existing agent
  - resolve_target, get_workload_summary, get_recent_events tools
  - layered context builder
  - single LLM call per turn
  - no kubectl at request time

### Phase 2 — Incident Intelligence
- incident-summarizer service
- incident_summaries table
- Historical context layer (Layer 3)
- get_incident_summary tool
- get_logs_excerpt tool (explicit drill-down)
- Extend observer to: StatefulSets, Jobs, CronJobs, PVCs

### Phase 3 — Optional Specialist Agents
*Only justified when:* orchestrator prompt complexity consistently exceeds 4000 tokens,
or specific query domains (logs, change analysis) need independent scaling.

If introduced:
- Router/orchestrator: intent classification + context assembly (existing orchestrator)
- Cluster diagnosis specialist: workload health reasoning
- Logs specialist: log pattern analysis, error extraction
- Change analysis specialist: diff between current and last-known-good state

Each specialist returns structured JSON, not prose. Router assembles final answer.

### Phase 4 — Action Workflows
- Separate action-executor deployment with dedicated SA
- Proposed actions shown to user as confirmation dialog before execution
- Full audit log of every action attempted
- Start with: restart deployment, scale deployment, cordon node
- Never auto-execute without user approval

---

## Multi-Agent Verdict

**Do not build a multi-agent system in Phase 1 or Phase 2.**

The timeout and context problems are caused by architecture gaps, not agent count.
Fixing the observer layer and context management will resolve the core issues.

Introduce specialist agents in Phase 3 only if:
1. Single orchestrator LLM prompts regularly exceed 4k tokens despite optimizations
2. Different query types need different model configurations (e.g. logs needs long context)
3. You want independent scaling or deployment of query domains

Even then: keep agents stateless, return structured output only, no peer-to-peer chat.

---

## Repository Structure

```
kube-crawler-1/
├── services/
│   ├── observer/              # Go — Kubernetes watcher
│   │   ├── cmd/
│   │   │   └── main.go
│   │   ├── internal/
│   │   │   ├── watcher/       # resource informers
│   │   │   ├── normalizer/    # raw object → compact facts
│   │   │   ├── store/         # postgres + redis writers
│   │   │   └── publisher/     # redis pub/sub
│   │   ├── go.mod
│   │   └── Dockerfile
│   ├── orchestrator/          # Python — LLM + context
│   │   ├── api/               # WebSocket + HTTP handlers
│   │   ├── context/           # context builder, session
│   │   ├── tools/             # tool implementations
│   │   ├── models/            # Pydantic models
│   │   ├── config.py
│   │   ├── main.py
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   └── summarizer/            # Python — background summarizer
│       ├── main.py
│       ├── rules.py
│       ├── requirements.txt
│       └── Dockerfile
├── shared/
│   └── migrations/
│       └── 001_initial.sql
├── src/                       # existing (keep for reference)
│   ├── agent/
│   └── chatbot/
├── k8s/
│   ├── global/
│   ├── observer/
│   ├── orchestrator/
│   ├── summarizer/
│   ├── postgres/
│   ├── redis/
│   └── chatbot/
├── config/
│   └── config.yaml
├── tests/
│   ├── test_tools.py
│   ├── test_context_builder.py
│   └── test_normalizer.py
└── docs/
    └── architecture.md        # this file
```

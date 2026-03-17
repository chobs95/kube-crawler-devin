-- Migration 001: Initial schema
-- Run once against the target Postgres database.

-- ─────────────────────────────────────────────────────────────────────────────
-- resource_state
-- Primary normalized state per resource. Upserted by observer on every change.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS resource_state (
    id               BIGSERIAL PRIMARY KEY,
    namespace        TEXT NOT NULL,
    kind             TEXT NOT NULL,
    name             TEXT NOT NULL,
    uid              TEXT NOT NULL,
    resource_version TEXT,
    phase            TEXT,
    ready            BOOLEAN,
    healthy          BOOLEAN,
    restart_count    INT         NOT NULL DEFAULT 0,
    image            TEXT,
    owner_kind       TEXT,
    owner_name       TEXT,
    node_name        TEXT,
    facts            JSONB       NOT NULL DEFAULT '{}',
    observed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_resource UNIQUE (namespace, kind, name)
);

CREATE INDEX IF NOT EXISTS idx_rs_namespace_kind  ON resource_state (namespace, kind);
CREATE INDEX IF NOT EXISTS idx_rs_owner           ON resource_state (namespace, owner_kind, owner_name);
CREATE INDEX IF NOT EXISTS idx_rs_unhealthy       ON resource_state (healthy) WHERE healthy = FALSE;
CREATE INDEX IF NOT EXISTS idx_rs_observed        ON resource_state (observed_at DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- event_timeline
-- Kubernetes events, deduplicated per (namespace, kind, name, reason, message).
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS event_timeline (
    id               BIGSERIAL PRIMARY KEY,
    namespace        TEXT        NOT NULL,
    involved_kind    TEXT        NOT NULL,
    involved_name    TEXT        NOT NULL,
    reason           TEXT        NOT NULL,
    message          TEXT        NOT NULL,
    severity         TEXT        NOT NULL DEFAULT 'Normal', -- Normal | Warning | Critical
    count            INT         NOT NULL DEFAULT 1,
    first_time       TIMESTAMPTZ,
    last_time        TIMESTAMPTZ NOT NULL,
    source_component TEXT,
    CONSTRAINT uq_event UNIQUE (namespace, involved_kind, involved_name, reason, message)
);

CREATE INDEX IF NOT EXISTS idx_et_involved   ON event_timeline (namespace, involved_kind, involved_name);
CREATE INDEX IF NOT EXISTS idx_et_severity   ON event_timeline (severity, last_time DESC);
CREATE INDEX IF NOT EXISTS idx_et_last_time  ON event_timeline (last_time DESC);
CREATE INDEX IF NOT EXISTS idx_et_recent_warn ON event_timeline (last_time DESC) WHERE severity IN ('Warning', 'Critical');

-- ─────────────────────────────────────────────────────────────────────────────
-- incident_summaries
-- Pre-computed workload health summaries written by incident-summarizer.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS incident_summaries (
    id            BIGSERIAL PRIMARY KEY,
    namespace     TEXT        NOT NULL,
    workload_kind TEXT        NOT NULL,
    workload_name TEXT        NOT NULL,
    severity      TEXT        NOT NULL DEFAULT 'ok', -- ok | degraded | critical
    summary       JSONB       NOT NULL DEFAULT '{}',
    computed_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at    TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_incident UNIQUE (namespace, workload_kind, workload_name)
);

CREATE INDEX IF NOT EXISTS idx_is_severity ON incident_summaries (severity) WHERE severity != 'ok';
CREATE INDEX IF NOT EXISTS idx_is_namespace ON incident_summaries (namespace);
CREATE INDEX IF NOT EXISTS idx_is_expires ON incident_summaries (expires_at);

-- ─────────────────────────────────────────────────────────────────────────────
-- conversations
-- Chat session history for context retrieval (last N turns per session).
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS conversations (
    id           BIGSERIAL PRIMARY KEY,
    session_id   TEXT        NOT NULL,
    turn         INT         NOT NULL,
    role         TEXT        NOT NULL, -- user | assistant | system
    content      TEXT        NOT NULL,
    namespace    TEXT,
    workload     TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conv_session ON conversations (session_id, turn);
CREATE INDEX IF NOT EXISTS idx_conv_created ON conversations (created_at DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- node_state
-- Node health, kept separate for efficient cluster-wide health queries.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS node_state (
    id               BIGSERIAL PRIMARY KEY,
    name             TEXT        NOT NULL UNIQUE,
    ready            BOOLEAN     NOT NULL DEFAULT TRUE,
    schedulable      BOOLEAN     NOT NULL DEFAULT TRUE,
    pressure_memory  BOOLEAN     NOT NULL DEFAULT FALSE,
    pressure_disk    BOOLEAN     NOT NULL DEFAULT FALSE,
    pressure_pid     BOOLEAN     NOT NULL DEFAULT FALSE,
    taints           JSONB,
    capacity         JSONB,
    allocatable      JSONB,
    observed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_node_unhealthy ON node_state (ready) WHERE ready = FALSE;

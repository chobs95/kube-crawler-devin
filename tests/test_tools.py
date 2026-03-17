"""
Unit tests for orchestrator tools.
Uses asyncpg/redis fakes — no real cluster or DB needed.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock

import sys
import os

# Add orchestrator to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "services", "orchestrator"))

from models.context import SessionContext
from tools.resolve_target import _extract_namespace, _guess_workload_name


# ─── resolve_target helpers ───────────────────────────────────────────────────

def test_extract_namespace_explicit():
    assert _extract_namespace("show me pods in namespace production") == "production"

def test_extract_namespace_short():
    assert _extract_namespace("ns: staging") == "staging"

def test_extract_namespace_none():
    assert _extract_namespace("why is checkout crashing") is None

def test_guess_workload_name_simple():
    name = _guess_workload_name("why is checkout crashing")
    assert name == "checkout"

def test_guess_workload_name_skips_stopwords():
    # All words in this sentence are stopwords — should return None
    name = _guess_workload_name("why are the pods failing")
    assert name is None


# ─── summarizer rules ─────────────────────────────────────────────────────────

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "services", "summarizer"))

from rules import classify_severity, build_summary


def make_pod(phase="Running", ready=True, restarts=0, waiting_reason=""):
    return {
        "phase": phase,
        "ready": ready,
        "restart_count": restarts,
        "facts": {"waiting_reason": waiting_reason},
    }


def test_classify_critical_crashloop():
    pods = [make_pod(waiting_reason="CrashLoopBackOff", ready=False, restarts=10)]
    summary = build_summary({"desired": 1, "ready": 0}, pods, [])
    assert classify_severity(summary) == "critical"


def test_classify_degraded_not_ready():
    pods = [make_pod(ready=False)]
    summary = build_summary({"desired": 1, "ready": 0}, pods, [])
    assert classify_severity(summary) in ("degraded", "critical")


def test_classify_ok():
    pods = [make_pod(ready=True, restarts=0)]
    summary = build_summary({"desired": 1, "ready": 1}, pods, [])
    assert classify_severity(summary) == "ok"


def test_classify_degraded_rollout():
    pods = [make_pod(ready=True)]
    summary = build_summary(
        {"desired": 3, "ready": 3, "rollout_progressing": True}, pods, []
    )
    assert classify_severity(summary) == "degraded"

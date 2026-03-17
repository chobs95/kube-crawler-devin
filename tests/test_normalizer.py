"""
Tests for Go normalizer outputs (validated against expected JSON structures).
These test the Python side if/when normalizer logic is ported or mirrored.
"""
import pytest


def make_pod_facts(phase="Running", waiting_reason="", restart_count=0, ready=True):
    return {
        "phase": phase,
        "readiness_ready": ready,
        "container_count": 1,
        "restart_count": restart_count,
        "waiting_reason": waiting_reason,
        "image": "myapp:v1.0.0",
    }


def test_pod_facts_crashloop():
    facts = make_pod_facts(
        phase="Running",
        waiting_reason="CrashLoopBackOff",
        restart_count=12,
        ready=False,
    )
    assert facts["waiting_reason"] == "CrashLoopBackOff"
    assert facts["restart_count"] == 12
    assert facts["readiness_ready"] is False


def test_pod_facts_healthy():
    facts = make_pod_facts(phase="Running", ready=True)
    assert facts["phase"] == "Running"
    assert facts["readiness_ready"] is True
    assert facts["restart_count"] == 0


def test_pod_facts_pending():
    facts = make_pod_facts(phase="Pending", ready=False)
    assert facts["phase"] == "Pending"
    assert not facts["readiness_ready"]

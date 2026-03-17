"""
Tests for context builder — verifies context assembly without real DB calls.
"""
import asyncio
import pytest
from unittest.mock import AsyncMock, patch

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "services", "orchestrator"))

from models.context import SessionContext, TargetResolution, WorkloadSummary
from context.builder import build_context


@pytest.fixture
def session():
    return SessionContext(session_id="test-123", namespace="production", turn=1)


@pytest.fixture
def target():
    return TargetResolution(
        namespace="production",
        kind="Deployment",
        name="checkout",
        confidence=0.9,
        source="message",
    )


@pytest.mark.asyncio
async def test_build_context_no_target(session):
    """If target is empty, return session-only context."""
    empty_target = TargetResolution()
    pg = AsyncMock()
    redis = AsyncMock()

    packet = await build_context(session, empty_target, pg, redis)

    assert packet.session.session_id == "test-123"
    assert packet.workload is None
    assert packet.events == []


@pytest.mark.asyncio
async def test_build_context_with_target(session, target):
    """Context builder calls tools concurrently and assembles packet."""
    mock_workload = WorkloadSummary(
        namespace="production",
        kind="Deployment",
        name="checkout",
        desired=3,
        ready=1,
        crashloop_count=2,
    )

    pg = AsyncMock()
    redis = AsyncMock()
    redis.get_resource = AsyncMock(return_value=None)

    with (
        patch("context.builder.get_workload_summary", return_value=mock_workload),
        patch("context.builder.get_recent_events", return_value=[
            {"reason": "BackOff", "message": "crash", "count": 5, "age": "3m", "severity": "Critical"}
        ]),
        patch("context.builder.get_incident_summary", return_value=None),
    ):
        packet = await build_context(session, target, pg, redis)

    assert packet.workload is not None
    assert packet.workload.crashloop_count == 2
    assert len(packet.events) == 1
    assert packet.events[0]["reason"] == "BackOff"

"""
LLM client wrapper.
Wraps OpenAI-compatible SDK (works with any OpenAI-compatible endpoint).
Single call per user turn — no multi-turn agent loops.
Hard timeout enforced.
"""
from __future__ import annotations

import asyncio
import json

from openai import AsyncOpenAI

from models.context import ContextPacket

_LLM_TIMEOUT = 15.0  # hard timeout in seconds

SYSTEM_PROMPT = """You are a Kubernetes diagnosis assistant.

You will receive structured context about a Kubernetes workload or cluster issue.
Your job is to:
1. Explain the likely cause of the problem concisely
2. Rank probable issues by likelihood
3. Suggest specific next diagnostic steps
4. If appropriate, suggest safe read-only kubectl commands the user could run
5. Be honest when data is missing — do not invent facts

Rules:
- Do NOT suggest writing to the cluster unless explicitly asked
- Do NOT repeat the input data back verbatim
- Be concise. Prefer bullet points over paragraphs
- If the context shows the workload is healthy, say so clearly
- Never hallucinate pod names, image tags, or error messages not present in the context
"""


class LLMClient:
    def __init__(self, api_key: str, base_url: str | None, model: str) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._model = model

    async def diagnose(
        self,
        packet: ContextPacket,
        user_message: str,
    ) -> str:
        """
        Single LLM call with the assembled context packet.
        Returns the assistant response as a string.
        Raises asyncio.TimeoutError if the LLM exceeds _LLM_TIMEOUT.
        """
        context_json = _render_context(packet)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Context:\n{context_json}\n\nQuestion: {user_message}",
            },
        ]

        # Prepend last few turns from session for continuity
        if packet.session.recent_turns:
            history = packet.session.recent_turns[-6:]  # max 3 pairs
            messages = [messages[0]] + history + [messages[-1]]

        try:
            response = await asyncio.wait_for(
                self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=0.2,
                    max_tokens=800,
                    stream=False,
                ),
                timeout=_LLM_TIMEOUT,
            )
        except asyncio.TimeoutError:
            return "I wasn't able to complete the analysis in time. Try narrowing your question to a specific workload."

        return response.choices[0].message.content or ""


def _render_context(packet: ContextPacket) -> str:
    """Render context packet as compact JSON for the LLM prompt."""
    ctx: dict = {}

    if packet.target and packet.target.namespace:
        ctx["target"] = {
            "namespace": packet.target.namespace,
            "kind": packet.target.kind,
            "name": packet.target.name,
        }

    if packet.incident:
        ctx["incident_summary"] = packet.incident

    if packet.workload:
        w = packet.workload
        ctx["workload"] = {
            k: v for k, v in {
                "desired": w.desired,
                "ready": w.ready,
                "updated": w.updated,
                "image": w.image,
                "rollout_progressing": w.rollout_progressing,
                "paused": w.paused,
                "total_restarts": w.total_restarts,
                "crashloop_count": w.crashloop_count,
                "pending_count": w.pending_count,
                "not_ready_count": w.not_ready_count,
                "waiting_reasons": w.waiting_reasons or None,
            }.items() if v is not None and v != [] and v != False
        }

    if packet.events:
        ctx["recent_events"] = [
            {"reason": e["reason"], "message": e["message"],
             "count": e["count"], "age": e["age"], "severity": e["severity"]}
            for e in packet.events
        ]

    if packet.related and packet.related.pods:
        ctx["pods"] = packet.related.pods[:10]

    if packet.logs:
        ctx["log_excerpt"] = {
            "pod": packet.logs.pod_name,
            "truncated": packet.logs.truncated,
            "lines": packet.logs.lines,
        }

    return json.dumps(ctx, indent=None, separators=(",", ":"))

"""
get_logs_excerpt: Fetches a bounded log excerpt from a pod.

This is the ONLY tool that performs a live kubectl call.
It is ONLY invoked when the user explicitly asks for logs.
Hard limits: 2000 chars, 10s timeout.
"""
from __future__ import annotations

import asyncio

from models.context import LogsExcerpt

_MAX_CHARS = 2000
_TIMEOUT_SECONDS = 10


async def get_logs_excerpt(
    namespace: str,
    pod_name: str,
    container: str | None = None,
    tail_lines: int = 50,
    previous: bool = False,
) -> LogsExcerpt:
    """
    Fetch a bounded log excerpt from a pod via kubectl.
    Only called on explicit user request ("show me logs", "what's the error").
    """
    cmd = [
        "kubectl", "logs",
        f"--namespace={namespace}",
        f"--tail={tail_lines}",
        pod_name,
    ]
    if container:
        cmd += [f"--container={container}"]
    if previous:
        cmd.append("--previous")

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        return LogsExcerpt(
            pod_name=pod_name,
            container=container,
            lines="[log fetch timed out]",
            truncated=True,
            previous=previous,
        )
    except Exception as e:
        return LogsExcerpt(
            pod_name=pod_name,
            container=container,
            lines=f"[log fetch failed: {e}]",
            truncated=False,
            previous=previous,
        )

    output = stdout.decode("utf-8", errors="replace")
    if stderr and not output:
        output = stderr.decode("utf-8", errors="replace")

    truncated = len(output) > _MAX_CHARS
    if truncated:
        output = output[-_MAX_CHARS:]  # keep the most recent lines

    return LogsExcerpt(
        pod_name=pod_name,
        container=container,
        lines=output,
        truncated=truncated,
        previous=previous,
    )

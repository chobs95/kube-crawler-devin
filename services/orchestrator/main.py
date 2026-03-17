"""
chat-orchestrator: FastAPI app.
Replaces the old src/agent/main.py.

Changes from old agent:
- No kubectl execution at request time (except explicit logs drill-down)
- No multi-turn agent loop (single LLM call per user turn)
- Structured context assembly before LLM call
- Session state in Redis, not in-memory
- Hard timeouts at every step
"""
from __future__ import annotations

import os

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from api.ws import handle_ws
from llm.client import LLMClient
from store.postgres import PGStore
from store.redis import RedisStore

app = FastAPI(title="kube-crawler orchestrator")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

# Dependency references (populated at startup)
_pg: PGStore | None = None
_redis: RedisStore | None = None
_llm: LLMClient | None = None


@app.on_event("startup")
async def startup() -> None:
    global _pg, _redis, _llm

    _pg = await PGStore.connect(os.environ["POSTGRES_DSN"])
    _redis = RedisStore.connect(os.getenv("REDIS_URL", "redis://redis:6379"))
    _llm = LLMClient(
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.getenv("OPENAI_BASE_URL"),
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
    )


@app.on_event("shutdown")
async def shutdown() -> None:
    if _pg:
        await _pg.close()
    if _redis:
        await _redis.close()


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await handle_ws(websocket, _pg, _redis, _llm)

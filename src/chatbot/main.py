import asyncio
import json
import logging
import os
import uuid
from typing import Dict

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from websockets import connect as ws_connect
from pathlib import Path

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PORT = int(os.getenv("PORT", 3002))
raw_agent_url = os.getenv("agent_SERVICE_URL", "http://agent-server.kube-crawler.svc.cluster.local:3001")
if raw_agent_url.startswith("http://"):
    raw_agent_url = "ws://" + raw_agent_url[len("http://") :]
elif raw_agent_url.startswith("https://"):
    raw_agent_url = "wss://" + raw_agent_url[len("https://") :]
agent_WS_URL = raw_agent_url if raw_agent_url.endswith("/ws") else raw_agent_url + "/ws"
BUILD_DIR = Path(__file__).parent / "build"

app = FastAPI(title="Kube Crawler Chatbot Server")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if BUILD_DIR.exists():
    app.mount("/static", StaticFiles(directory=BUILD_DIR / "static"), name="static")


async def relay_to_agent(message: str) -> str:
    async with ws_connect(agent_WS_URL) as websocket:
        await websocket.send(message)
        response = await websocket.recv()
        return response


@app.get("/healthz")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/")
async def serve_root() -> FileResponse:
    index_path = BUILD_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend build not found")
    return FileResponse(index_path)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    session_id = uuid.uuid4().hex
    conversation_history = []
    logger.info("Client connected to chatbot websocket session=%s", session_id)
    try:
        while True:
            user_input = await websocket.receive_text()
            conversation_history.append({"role": "user", "message": user_input})
            logger.info(
                "session=%s role=user message=%s",
                session_id,
                user_input,
            )
            try:
                agent_response = await relay_to_agent(user_input)
            except Exception as exc:  # pylint: disable=broad-except
                logger.exception("agent relay failed session=%s", session_id)
                agent_response = (
                    "I encountered an error while querying the AI backend. "
                    "Please try again later."
                )
            conversation_history.append({"role": "bot", "message": agent_response})
            logger.info(
                "session=%s role=bot message=%s",
                session_id,
                agent_response,
            )
            await websocket.send_text(agent_response)
    except WebSocketDisconnect:
        logger.info("Client disconnected from chatbot websocket session=%s", session_id)
    except Exception as exc:  # pylint: disable=broad-except
        logger.exception("Unexpected error in websocket handler session=%s: %s", session_id, exc)
    finally:
        logger.info(
            "session=%s conversation_log=%s",
            session_id,
            json.dumps(conversation_history, ensure_ascii=False),
        )
        await websocket.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)

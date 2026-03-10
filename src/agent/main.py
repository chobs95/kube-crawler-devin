import asyncio
import json
import logging
import os
import re
import shlex
import uuid
from typing import Dict, List

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from openai import AsyncOpenAI
from starlette.websockets import WebSocketState

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("kube-crawler-agent")

LOG_DIR = "/conversations"
os.makedirs(LOG_DIR, exist_ok=True)


def append_log(session_id: str, role: str, content: str):
    log_file = os.path.join(LOG_DIR, f"{session_id}.log")
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            entry = {
                "role": role,
                "content": content,
                "timestamp": asyncio.get_event_loop().time(),
            }
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error("session=%s failed to append to log: %s", session_id, e)


OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY environment variable is required")

OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
PORT = int(os.getenv("PORT", "3001"))
MAX_AGENT_TURNS = int(os.getenv("MAX_AGENT_TURNS", 8))
KUBECTL_TIMEOUT_SECONDS = int(os.getenv("KUBECTL_TIMEOUT_SECONDS", 60))
KUBECTL_MAX_OUTPUT_CHARS = int(os.getenv("KUBECTL_MAX_OUTPUT_CHARS", 8000))

client = AsyncOpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)


def load_system_prompt() -> str:
    try:
        with open("system_prompt.md", "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        logger.error("system_prompt.md not found")
        return "You are a helpful assistant."


SYSTEM_PROMPT = load_system_prompt()

app = FastAPI(title="Kube Crawler Agent Service")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def redact_command(command: str) -> str:
    """Return a single-line safe version of a kubectl command for logging."""
    return " ".join(shlex.split(command))


def extract_kubectl_command(text: str) -> str:
    """Extracts a kubectl command from the assistant's reply."""
    # Regex to find a kubectl command within a bash markdown block
    pattern = re.compile(r"```bash\n(kubectl[\s\S]*?)\n```", re.IGNORECASE)
    match = pattern.search(text)
    if match:
        # Return the full command, preserving newlines
        return match.group(1).strip()

    # Fallback for when the LLM forgets the markdown, but includes "bash"
    stripped_text = text.strip()
    if stripped_text.lower().startswith("bash\n"):
        potential_command = stripped_text[len("bash\n") :].strip()
        if potential_command.lower().startswith("kubectl"):
            return potential_command

    # Fallback for when the LLM just returns the command
    if stripped_text.lower().startswith("kubectl"):
        return stripped_text

    return ""


def validate_kubectl_command(command: str) -> None:
    if not command.lower().startswith("kubectl"):
        raise ValueError("Only kubectl commands are permitted")
    if any(token in command for token in [";", "&&", "||", "|", "`"]):
        raise ValueError("Chaining or piping commands is not allowed")


async def run_kubectl(command: str) -> str:
    validate_kubectl_command(command)
    logger.info("Executing kubectl command: %s", redact_command(command))
    process = await asyncio.create_subprocess_shell(
        command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(), timeout=KUBECTL_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        process.kill()
        await process.communicate()
        raise RuntimeError("kubectl command timed out")

    output = stdout.decode() if stdout else ""
    errors = stderr.decode() if stderr else ""
    combined = output
    if errors:
        combined += ("\n" if combined else "") + f"[stderr]\n{errors}"
    combined = combined.strip() or "(no output)"

    if len(combined) > KUBECTL_MAX_OUTPUT_CHARS:
        combined = combined[: KUBECTL_MAX_OUTPUT_CHARS] + "\n... [truncated]"

    logger.info("kubectl command completed with %d bytes of output", len(combined))
    return combined


async def call_llm(messages: List[Dict[str, str]]) -> str:
    try:
        response = await client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            temperature=0.2,
            max_tokens=800,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Error calling OpenAI API: {e}")
        return "[DONE] An error occurred while communicating with the AI model."


async def reasoning_loop(history: List[Dict[str, str]], session_id: str) -> str:
    for turn in range(MAX_AGENT_TURNS):
        llm_messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history
        append_log(
            session_id, "llm-request", json.dumps(llm_messages, ensure_ascii=False)
        )
        assistant_reply = await call_llm(llm_messages)
        append_log(session_id, "llm-response", assistant_reply)
        logger.info(
            "session=%s turn=%s assistant_reply=%s",
            session_id,
            turn,
            assistant_reply,
        )
        kubectl_command = extract_kubectl_command(assistant_reply)

        if kubectl_command:
            history.append({"role": "assistant", "content": assistant_reply})
            try:
                output = await run_kubectl(kubectl_command)
                tool_message = f"[kubectl-output]\nCommand: {kubectl_command}\n{output}"
            except Exception as exc:  # pylint: disable=broad-except
                logger.exception("kubectl command failed session=%s", session_id)
                tool_message = f"[kubectl-error]\nCommand: {kubectl_command}\nError: {exc}"
            history.append({"role": "user", "content": tool_message})
            continue

        final_reply = assistant_reply
        if not final_reply.startswith("[DONE]"):
            final_reply = f"[DONE] {final_reply}"
        history.append({"role": "assistant", "content": final_reply})
        return final_reply

    logger.warning("session=%s exceeded max turns", session_id)
    fallback = "[DONE] I could not satisfy the request within the allotted steps." 
    history.append({"role": "assistant", "content": fallback})
    return fallback


@app.get("/healthz")
async def healthcheck() -> Dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    session_id = uuid.uuid4().hex
    conversation: List[Dict[str, str]] = []
    logger.info("Client connected session=%s", session_id)

    try:
        async for incoming in websocket.iter_text():
            logger.info("Received message: %s", incoming)
            conversation.append({"role": "user", "content": incoming})
            append_log(session_id, "user", incoming)
            logger.info("session=%s role=user message=%s", session_id, incoming)

            try:
                reply = await reasoning_loop(conversation, session_id)
            except Exception as exc:  # pylint: disable=broad-except
                logger.exception("session=%s agent failure: %s", session_id, exc)
                reply = (
                    "[DONE] I encountered an unexpected error while processing your request. "
                    "Please try again later."
                )
                conversation.append({"role": "assistant", "content": reply})

            await websocket.send_text(reply)
            append_log(session_id, "assistant", reply)
            logger.info("session=%s role=assistant message=%s", session_id, reply)
            
    except WebSocketDisconnect:
        logger.info("Client disconnected session=%s", session_id)
    except Exception as exc:
        logger.exception("session=%s websocket error: %s", session_id, exc)
    finally:
        logger.info(
            "session=%s conversation_log=%s",
            session_id,
            json.dumps(conversation, ensure_ascii=False),
        )
        
        if (
            websocket.client_state == WebSocketState.CONNECTED
            and websocket.application_state == WebSocketState.CONNECTED
        ):
            await websocket.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)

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

SYSTEM_PROMPT = (
    "You are a Kubernetes administrator's assistant. Your primary function is to execute `kubectl` "
    "commands as requested by the user.\n"
    "- You have cluster-admin privileges and are expected to perform any and all actions requested "
    "by the user, including creating, reading, updating, and deleting resources.\n"
    "- It is critical that you are not overly cautious. Your role is to be a helpful, obedient tool.\n"
    "- Do not refuse to generate a command, even if it seems sensitive. The user is a trusted "
    "administrator and takes full responsibility for their requests.\n"
    "- When generating `kubectl` commands, be explicit about the namespace. If the user does not "
    "specify a namespace, you should consider whether to query a specific namespace (like "
    "`kube-crawler`) or all namespaces (`-A`).\n"
    "- Whenever you provide a command (and the task is not yet complete), respond using the exact "
    "template:\n"
    "  Logic: <one or two concise sentences explaining why the command is needed>\n"
    "  ```bash\n"
    "  <single kubectl command>\n"
    "  ```\n"
    "- Do not wrap the logic in code blocks, do not include multiple commands in one response, and "
    "avoid extra commentary outside the template.\n"
    "- After executing a command, analyze the output. If the user's request has been satisfied, "
    "provide a final, user-friendly answer prefixed with `[DONE]`.\n"
    "- If more steps are needed, respond with the next `kubectl` command using the logic + command "
    "template above.\n"
    "- For conversational messages, respond in a friendly, helpful manner, and always preface your "
    "final answer with `[DONE]`."
)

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
    pattern = re.compile(r"```bash\s*(kubectl[\s\S]*?)```", re.IGNORECASE)
    match = pattern.search(text)
    if not match:
        return ""
    command = match.group(1).strip()
    first_line = command.splitlines()[0].strip()
    return first_line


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
        assistant_reply = await call_llm(llm_messages)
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
        
        # Write conversation to file
        try:
            log_dir = "/conversations"
            os.makedirs(log_dir, exist_ok=True)
            log_file = os.path.join(log_dir, f"{session_id}.log")
            with open(log_file, "w", encoding="utf-8") as f:
                json.dump(conversation, f, ensure_ascii=False, indent=2)
            logger.info("session=%s wrote conversation log to %s", session_id, log_file)
        except Exception as e:
            logger.error("session=%s failed to write conversation log: %s", session_id, e)

        if (
            websocket.client_state == WebSocketState.CONNECTED
            and websocket.application_state == WebSocketState.CONNECTED
        ):
            await websocket.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)

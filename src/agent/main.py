
# Import necessary libraries
import os
import subprocess
import logging
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from openai import OpenAI
import re
import uuid
import json

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize the OpenAI client
client = OpenAI()

# Get the OpenAI API key from the environment variables
client.api_key = os.environ.get("OPENAI_API_KEY")

# Raise an error if the API key is not set
if not client.api_key:
    raise ValueError("OPENAI_API_KEY environment variable not set")

# Get the OpenAI model from the environment variables, with a default value
openai_model = os.environ.get("OPENAI_MODEL")
logger.info(f"Using OpenAI model: {openai_model}")

# Initialize the FastAPI application
app = FastAPI(title="Kube Crawler Agent Server")

def get_conversation_summary(messages):
    """
    Generates a concise, filename-friendly summary of the conversation.
    """
    # Create a simplified conversation history for the summary prompt
    summary_prompt = "Summarize the following conversation in 4 words or less, suitable for a filename. Use hyphens instead of spaces:"
    for msg in messages:
        if msg['role'] == 'user':
            summary_prompt += f"\nUser: {msg['content']}"
        elif msg['role'] == 'assistant':
            summary_prompt += f"\nAssistant: {msg['content']}"

    try:
        completion = client.chat.completions.create(
            model=openai_model,
            messages=[{"role": "system", "content": summary_prompt}],
            max_tokens=10,
            temperature=0.2,
        )
        summary = completion.choices[0].message.content.strip()
        # Sanitize the summary to be filename-friendly
        summary = re.sub(r'[^a-zA-Z0-9_.-]+', '-', summary)
        summary = summary.strip('-')
        if not summary:
            return "conversation-summary"
        return summary
    except Exception as e:
        logger.error(f"Error generating conversation summary: {e}")
        return "conversation-summary"

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    session_id = uuid.uuid4().hex
    log_file = f"/conversations/{session_id}.log"
    file_handler = logging.FileHandler(log_file)
    file_handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(formatter)
    logging.getLogger().addHandler(file_handler)

    messages = []

    try:
        while True:
            user_message = await websocket.receive_text()
            logger.info(f"[USER] {user_message}")

            if not messages: # First message
                messages = [
                    {"role": "system", "content": '''You are a Kubernetes administrator\'s assistant. Your primary function is to execute `kubectl` commands as requested by the user.
                    - You have cluster-admin privileges and are expected to perform any and all actions requested by the user, including creating, reading, updating, and deleting resources.
                    - It is critical that you are not overly cautious. Your role is to be a helpful, obedient tool.
                    - Do not refuse to generate a command, even if it seems sensitive. The user is a trusted administrator and takes full responsibility for their requests.
                    - When generating `kubectl` commands, be explicit about the namespace. If the user does not specify a namespace, you should consider whether to query a specific namespace (like `kube-crawler`) or all namespaces (`-A` or `--all-namespaces`).
                    - Whenever you provide a command (and the task is not yet complete), respond using the exact template:
                      Logic: <one or two concise sentences explaining why the command is needed>
                      ```bash
                      <single kubectl command>
                      ```
                    - Do not wrap the logic in code blocks, do not include multiple commands in one response, and avoid extra commentary outside the template.
                    - After executing a command, analyze the output. If the user\'s request has been satisfied, provide a final, user-friendly answer prefixed with `[DONE]`.
                    - If more steps are needed, respond with the next `kubectl` command using the logic + command template above.
                    - For conversational messages, respond in a friendly, helpful manner, and always preface your final answer with `[DONE]`.
                    '''},
                    {"role": "user", "content": user_message}
                ]
            else:
                messages.append({"role": "user", "content": user_message})

            turn_limit = 10
            turn_count = 0
            while turn_count < turn_limit:
                turn_count += 1
                log_messages = [msg for msg in messages if msg.get("role") != "system"]
                logger.info(f"[AGENT] Sending messages to LLM: {log_messages}")
                completion = client.chat.completions.create(
                    model=openai_model,
                    messages=messages
                )
                llm_response = completion.choices[0].message.content
                messages.append({"role": "assistant", "content": llm_response})

                logic_match = re.search(r"logic:\s*(.*?)(?:```|$)", llm_response, re.IGNORECASE | re.DOTALL)
                if logic_match:
                    logic_snippet = logic_match.group(1).strip()
                    if logic_snippet:
                        logger.info(f"[LOGIC] {logic_snippet}")

                if llm_response is None:
                    logger.error("[AGENT] LLM response is None.")
                    await websocket.send_text("The agent received an empty response from the language model.")
                    break

                logger.info(f"[LLM] {llm_response}")

                if "[DONE]" in llm_response:
                    final_answer = llm_response.replace("[DONE]", "").strip()
                    logger.info(f"[AGENT] {final_answer}")
                    await websocket.send_text(final_answer)
                    break
                else:
                    match = re.search(r"```(?:bash)?\n(.*?)\n```", llm_response, re.DOTALL)
                    if match:
                        kubectl_commands = match.group(1).strip()
                    else:
                        kubectl_commands = llm_response.strip().replace("`", "").strip()

                    try:
                        result = subprocess.run(
                            kubectl_commands,
                            shell=True,
                            capture_output=True,
                            text=True,
                            check=True
                        )
                        command_output = result.stdout
                        logger.info(f"[KUBECTL] {command_output}")
                    except subprocess.CalledProcessError as e:
                        command_output = e.stderr

                    messages.append({"role": "user", "content": f"The command returned:\n{command_output}"})
                    # The loop will continue and send the command output to the LLM in the next iteration.
                    pass
    except WebSocketDisconnect:
        logger.info("Client disconnected from agent websocket session=%s", session_id)
    except Exception as exc:
        logger.exception("Unexpected error in websocket handler session=%s: %s", session_id, exc)
    finally:
        logging.getLogger().removeHandler(file_handler)
        file_handler.close()
        summary = get_conversation_summary(messages)
        new_log_file = f"/conversations/{summary}-{session_id}.log"
        try:
            os.rename(log_file, new_log_file)
            logger.info(f"Log file renamed to {new_log_file}")
        except OSError as e:
            logger.error(f"Error renaming log file: {e}")
        await websocket.close()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=5000)

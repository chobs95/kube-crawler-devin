
# Import necessary libraries
import os
import subprocess
import logging
from flask import Flask, request, jsonify
from openai import OpenAI
import re

# Configure logging
logging.basicConfig(level=logging.INFO)

# Initialize the OpenAI client
client = OpenAI()

# Get the OpenAI API key from the environment variables
client.api_key = os.environ.get("OPENAI_API_KEY")

# Raise an error if the API key is not set
if not client.api_key:
    raise ValueError("OPENAI_API_KEY environment variable not set")

# Get the OpenAI model from the environment variables, with a default value
openai_model = os.environ.get("OPENAI_MODEL")
logging.info(f"Using OpenAI model: {openai_model}")

# Initialize the Flask application
app = Flask(__name__)

# Define the /process endpoint, which accepts POST requests
@app.route("/process", methods=["POST"])
def process_message():

    # Get the user's message from the request body
    data = request.get_json()
    user_message = data.get("message")
    logging.info(f"[USER] {user_message}")

    # Return an error if no message is provided
    if not user_message:
        return jsonify({"error": "No message provided"}), 400

    # Initialize the conversation history with a system prompt and the user's message
    messages = [
        {"role": "system", "content": """You are a Kubernetes administrator's assistant. Your primary function is to execute `kubectl` commands as requested by the user.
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
        - After executing a command, analyze the output. If the user's request has been satisfied, provide a final, user-friendly answer prefixed with `[DONE]`.
        - If more steps are needed, respond with the next `kubectl` command using the logic + command template above.
        - For conversational messages, respond in a friendly, helpful manner, and always preface your final answer with `[DONE]`.
        """},
        {"role": "user", "content": user_message}
    ]

    # Start a loop to handle the conversation, with a turn limit
    turn_limit = 10
    turn_count = 0
    while turn_count < turn_limit:
        turn_count += 1
        # Log the messages being sent to the LLM
        # Log the messages being sent to the LLM, excluding the system prompt
        log_messages = [msg for msg in messages if msg.get("role") != "system"]
        logging.info(f"[AGENT] Sending messages to LLM: {log_messages}")
        # Send the conversation history to the LLM to get the next action
        completion = client.chat.completions.create(
            model=openai_model,
            messages=messages
        )
        llm_response = completion.choices[0].message.content

        logic_match = re.search(r"logic:\s*(.*?)(?:```|$)", llm_response, re.IGNORECASE | re.DOTALL)
        if logic_match:
            logic_snippet = logic_match.group(1).strip()
            if logic_snippet:
                logging.info(f"[LOGIC] {logic_snippet}")
 
        # Check if the LLM response is None
        if llm_response is None:
            logging.error("[AGENT] LLM response is None.")
            return jsonify({"response": "The agent received an empty response from the language model."}), 500

        # Log the LLM's response
        logging.info(f"[LLM] {llm_response}")

        # Check if the LLM has provided a final answer
        if "[DONE]" in llm_response:
            # Extract the final answer from the LLM's response
            final_answer = llm_response.replace("[DONE]", "").strip()
            logging.info(f"[AGENT] {final_answer}")
            # Return the final answer to the user
            return jsonify({"response": final_answer})
        else:
            # If the LLM's response is not a final answer, it's a kubectl command
            # If the LLM's response is not a final answer, it's a kubectl command
            # Use regex to find the command in the markdown block
            match = re.search(r"```(?:bash)?\n(.*?)\n```", llm_response, re.DOTALL)
            if match:
                kubectl_commands = match.group(1).strip()
            else:
                # If no markdown block is found, assume the whole response is the command
                kubectl_commands = llm_response.strip().replace("`", "").strip()

            # Execute the kubectl command
            try:
                result = subprocess.run(
                    kubectl_commands,
                    shell=True,
                    capture_output=True,
                    text=True,
                    check=True
                )
                # Get the output of the command
                command_output = result.stdout
                logging.info(f"[KUBECTL] {command_output}")
            except subprocess.CalledProcessError as e:
                # If the command fails, get the error message
                command_output = e.stderr

            # Add the command's output to the conversation history
            messages.append({"role": "user", "content": f"The command returned:\n{command_output}"})

            # The loop will continue and send the command output to the LLM in the next iteration.
            pass

    # If the loop finishes without a final answer, return an error message
    return jsonify({"response": "The agent could not complete the request after multiple steps."}), 500


# Run the Flask application
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

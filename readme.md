# Kube Crawler

Kube Crawler is an AI-powered Kubernetes agent that allows you to interact with your cluster using natural language. It consists of a backend agent service and a frontend chatbot interface.

## System Architecture

The system is composed of two main components: the **Agent Service** and the **Chatbot Frontend**. The agent service is a FastAPI application that processes user queries, interacts with the OpenAI LLM, and executes `kubectl` commands. The chatbot frontend is a React-based web interface for users to chat with the agent.

```
+------+   Interacts with   +-------------------+   WebSocket /ws   +---------------+
"
| User | -----------------> | Chatbot Frontend  | ---------------> | Agent Service |
"
"+------+                    +-------------------+                  +---------------+
"
"                                                                           |
"
"                                                                           | Uses
"
"                                                                           v
"
"                                                                     +------------+
"
"                                                                     | OpenAI LLM |
"
"                                                                     +------------+
"
"                                                                           |
"
"                                                                           | Executes
"
"                                                                           v
"
"                                                                     +-------------+
"
"                                                                     | kubectl CLI |
"
"                                                                     +-------------+
"
"                                                                           |
"
"                                                                           | Manages
"
"                                                                           v
"
"                                                                 +--------------------+
"
"                                                                 | Kubernetes Cluster |
"
"                                                                 +--------------------+
```

## Process Flows

### User Query Processing

When a user sends a message, it is sent to the agent service via a WebSocket connection. The agent then uses the message history and a set of available tools to prompt the LLM. The LLM can then decide to call a tool, such as the `kubectl` tool, to get information from the Kubernetes cluster. The tool output is then sent back to the LLM, which generates a natural language response for the user.

```
   User                 Frontend                Agent                   LLM                   Kubectl
    |                      |                      |                      |                      |
    |--- Sends message --->|                      |                      |                      |
    | (e.g., "List pods")  |                      |                      |                      |
    |                      |--- WebSocket msg --->|                      |                      |
    |                      |                      |--- History + tools ->|                      |
    |                      |                      |                      |--- Tool call (kubectl) -->|
    |                      |                      |                      |                      |--- Executes cmd --->|
    |                      |                      |                      |                      |<-- Command output --|
    |                      |                      |<-- Tool output ------|                      |
    |                      |                      |--- Tool output ---->|                      |
    |                      |                      |                      |--- Natural language ->|
    |                      |<-- Response ---------|                      |                      |
    |<-- Displays response |                      |                      |                      |
    |                      |                      |                      |                      |
```

### Kubernetes Deployment

The application is deployed to a Kubernetes cluster using a `namespace` for isolation. The agent and chatbot each have a `Deployment`, a `Service`, and a `Secret` for configuration.

```
+-------------------------------------------------+
|              kube-crawler Namespace             |
|                                                 |
|  +------------------+      +------------------+ |
|  |      Agent       |      |     Chatbot      | |
|  |------------------|      |------------------| |
|  | +--------------+ |      | +--------------+ | |
|  | |  Deployment  | |      | |  Deployment  | | |
|  | +--------------+ |      | +--------------+ | |
|  |        |         |      |        |         | |
|  |        v         |      |        v         | |
|  |   +---------+    |      |   +---------+    | |
|  |   | Service |    |      |   | Service |<---+ |
|  |   +---------+    |      |   +---------+    | |
|  | +--------------+ |      | +--------------+ | |
|  | |   Secret     | |      | |    Secret    | | |
|  | +--------------+ |      | +--------------+ | |
|  +------------------+      +------------------+ |
+-------------------------------------------------+
       ^
       |
+--------------+
|   Ingress    |
+--------------+
```

## Components

### Agent Service (`src/agent/`)

*   **`main.py`**: Entry point. Sets up FastAPI, WebSocket handler, and the `strands` agent.
*   **Tools**: Custom `kubectl` tool for cluster interaction.
*   **Model**: Uses OpenAI's models via the `strands` library.

### Chatbot Frontend (`src/chatbot/`)

*   **React App**: Provides the chat interface.
*   **WebSocket**: Connects to the agent for real-time communication.

## Getting Started

1.  **Prerequisites**:
    *   Kubernetes cluster (e.g., Minikube, Kind, or a cloud provider).
    *   `kubectl` installed and configured.
    *   OpenAI API Key.

2.  **Deploy to Kubernetes**:
    Apply the Kubernetes manifests to your cluster:
    ```bash
    kubectl apply -f k8s/global/namespace.yaml
    kubectl apply -f k8s/agent/ -n kube-crawler
    kubectl apply -f k8s/chatbot/ -n kube-crawler
    ```
    You will need to create secrets for the OpenAI API key.

3.  **Running Locally**:

    **Agent**:
    ```bash
    export OPENAI_API_KEY="your-key"
    export OPENAI_MODEL="gpt-4"
    # Install dependencies
    pip install -r requirements-agent.txt
    # Run server
    uvicorn src.agent.main:app --reload --port 3001
    ```

    **Frontend**:
    ```bash
    cd src/chatbot
    npm install
    npm start
    ```

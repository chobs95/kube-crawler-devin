#!/bin/bash
# build-and-push.sh
# Builds, pushes, and deploys all kube-crawler services.
# Run from the repo root.
#
# Usage:
#   ./build-and-push.sh              # build + deploy everything
#   ./build-and-push.sh --no-build   # deploy only (skip image builds, reuse latest TAG from k8s)
#   ./build-and-push.sh --skip-infra # build + deploy apps only (skip postgres/redis apply)

set -euo pipefail

REGISTRY="europe-west2-docker.pkg.dev/charlier-sandbox-pdz1f/barclays"
NAMESPACE="kube-crawler"
TAG=$(date +%s)

NO_BUILD=false
SKIP_INFRA=false

for arg in "$@"; do
  case $arg in
    --no-build)   NO_BUILD=true ;;
    --skip-infra) SKIP_INFRA=true ;;
  esac
done

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

log()  { echo ""; echo "▶  $*"; }
ok()   { echo "   ✓  $*"; }
fail() { echo "   ✗  $*" >&2; exit 1; }

require_tool() {
  command -v "$1" >/dev/null 2>&1 || fail "$1 is required but not installed"
}

require_tool podman
require_tool kubectl

# ─────────────────────────────────────────────────────────────────────────────
# 1. Build & push images
# ─────────────────────────────────────────────────────────────────────────────

if [ "$NO_BUILD" = false ]; then
  log "Building images (TAG=${TAG})"

  # Observer (Go — multi-stage, build context is services/observer/)
  log "Building kube-crawler-observer..."
  podman build --platform=linux/amd64 \
    -f services/observer/Dockerfile \
    -t "${REGISTRY}/kube-crawler-observer:${TAG}" \
    services/observer/
  podman push "${REGISTRY}/kube-crawler-observer:${TAG}"
  ok "observer pushed"

  # Orchestrator (Python, build context is services/orchestrator/)
  log "Building kube-crawler-orchestrator..."
  podman build --platform=linux/amd64 \
    -f services/orchestrator/Dockerfile \
    -t "${REGISTRY}/kube-crawler-orchestrator:${TAG}" \
    services/orchestrator/
  podman push "${REGISTRY}/kube-crawler-orchestrator:${TAG}"
  ok "orchestrator pushed"

  # Summarizer (Python, build context is services/summarizer/)
  log "Building kube-crawler-summarizer..."
  podman build --platform=linux/amd64 \
    -f services/summarizer/Dockerfile \
    -t "${REGISTRY}/kube-crawler-summarizer:${TAG}" \
    services/summarizer/
  podman push "${REGISTRY}/kube-crawler-summarizer:${TAG}"
  ok "summarizer pushed"

  # Chatbot (nginx static, build context is repo root)
  log "Building kube-crawler-chatbot..."
  podman build --no-cache --platform=linux/amd64 \
    -f chatbot.Dockerfile \
    -t "${REGISTRY}/kube-crawler-chatbot:${TAG}" \
    .
  podman push "${REGISTRY}/kube-crawler-chatbot:${TAG}"
  ok "chatbot pushed"

else
  log "--no-build set, skipping image builds"
  # Derive TAG from the currently deployed orchestrator image
  TAG=$(kubectl get deployment chat-orchestrator -n "${NAMESPACE}" \
    -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null \
    | cut -d: -f2 || echo "latest")
  log "Reusing TAG=${TAG}"
fi

# ─────────────────────────────────────────────────────────────────────────────
# 2. Infrastructure (postgres, redis, RBAC)
#    Idempotent — safe to run on every deploy.
# ─────────────────────────────────────────────────────────────────────────────

if [ "$SKIP_INFRA" = false ]; then
  log "Applying infrastructure manifests..."

  kubectl apply -f k8s/global/
  ok "namespace"

  # Postgres (StatefulSet + headless Service)
  kubectl apply -f k8s/postgres/statefulset.yaml
  ok "postgres statefulset"

  # Wait for postgres to be ready before continuing
  log "Waiting for postgres to be ready..."
  kubectl rollout status statefulset/postgres -n "${NAMESPACE}" --timeout=120s
  ok "postgres ready"

  # Redis
  kubectl apply -f k8s/redis/deployment.yaml
  ok "redis"

  # Observer RBAC (read-only ClusterRole)
  kubectl apply -f k8s/observer/rbac.yaml
  ok "observer RBAC"

  # Orchestrator ConfigMap (model/URL config)
  kubectl apply -f k8s/orchestrator/deployment.yaml --dry-run=client -o yaml \
    | grep -A100 "kind: ConfigMap" | kubectl apply -f - 2>/dev/null || true

  # Check required secrets exist
  for secret in openai-secret postgres-credentials; do
    kubectl get secret "${secret}" -n "${NAMESPACE}" >/dev/null 2>&1 \
      || fail "Secret '${secret}' not found in namespace ${NAMESPACE}. Create it before deploying."
  done
  ok "secrets verified"

fi

# ─────────────────────────────────────────────────────────────────────────────
# 3. Apply static manifests (Services, ConfigMaps, etc.)
# ─────────────────────────────────────────────────────────────────────────────

log "Applying application manifests..."

kubectl apply -f k8s/chatbot/service.yaml
kubectl apply -f k8s/chatbot/configmap.yaml
ok "chatbot service + configmap"

# Apply orchestrator Service + ConfigMap (strip out the Deployment, tag it below)
kubectl apply -f k8s/orchestrator/deployment.yaml
ok "orchestrator service + configmap"

# ─────────────────────────────────────────────────────────────────────────────
# 4. Deploy applications with substituted image tags
# ─────────────────────────────────────────────────────────────────────────────

log "Deploying application pods (TAG=${TAG})..."

CONFIG_HASH=$(shasum -a 256 nginx.conf | awk '{print $1}')

# Chatbot (nginx + static HTML)
sed -e "s/__TAG__/${TAG}/g" -e "s/__CONFIG_HASH__/${CONFIG_HASH}/g" \
  k8s/chatbot/deployment.yaml | kubectl apply -f -
ok "chatbot deployment"

# Observer
sed "s/__TAG__/${TAG}/g" k8s/observer/deployment.yaml | kubectl apply -f -
ok "observer deployment"

# Orchestrator
sed "s/__TAG__/${TAG}/g" k8s/orchestrator/deployment.yaml | kubectl apply -f -
ok "orchestrator deployment"

# Summarizer
sed "s/__TAG__/${TAG}/g" k8s/summarizer/deployment.yaml | kubectl apply -f -
ok "summarizer deployment"

# ─────────────────────────────────────────────────────────────────────────────
# 5. Wait for rollouts
# ─────────────────────────────────────────────────────────────────────────────

log "Waiting for rollouts..."

kubectl rollout status deployment/chatbot-server    -n "${NAMESPACE}" --timeout=180s && ok "chatbot ready"
kubectl rollout status deployment/chat-orchestrator -n "${NAMESPACE}" --timeout=180s && ok "orchestrator ready"
kubectl rollout status deployment/kube-observer     -n "${NAMESPACE}" --timeout=180s && ok "observer ready"
kubectl rollout status deployment/incident-summarizer -n "${NAMESPACE}" --timeout=120s && ok "summarizer ready"

# ─────────────────────────────────────────────────────────────────────────────
# 6. Print status
# ─────────────────────────────────────────────────────────────────────────────

log "Deployment complete (TAG=${TAG})"
echo ""
echo "  Pods:"
kubectl get pods -n "${NAMESPACE}" --no-headers \
  | awk '{printf "    %-40s %s\n", $1, $3}'

echo ""
EXTERNAL_IP=$(kubectl get svc chatbot-server-service -n "${NAMESPACE}" \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
echo "  Chatbot URL: http://${EXTERNAL_IP}/"
echo ""

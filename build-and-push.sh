#!/bin/bash
# build-and-push.sh
# Provisions GCP infrastructure with Terraform, then builds, pushes, and
# deploys all kube-crawler services.
# Run from the repo root.
#
# Usage:
#   ./build-and-push.sh                        # provision + build + deploy everything
#   ./build-and-push.sh --no-build              # deploy only (skip image builds, reuse latest TAG from k8s)
#   ./build-and-push.sh --skip-infra            # build + deploy apps only (skip postgres/redis apply)
#   ./build-and-push.sh --skip-terraform        # skip Terraform provisioning
#   ./build-and-push.sh --terraform-plan-only   # run Terraform init + plan without applying
#
# Environment variables:
#   GOOGLE_APPLICATION_CREDENTIALS  Path to a GCP service-account key JSON file.
#                                   If unset, the script falls back to the active
#                                   gcloud application-default credentials.
#   GOOGLE_PROJECT                  (optional) Override the GCP project ID.
#   GOOGLE_REGION                   (optional) Override the GCP region.
#   GOOGLE_ZONE                     (optional) Override the GCP zone.
#   TF_VAR_*                        Any Terraform variable can be overridden via
#                                   the standard TF_VAR_ prefix (e.g. TF_VAR_k8s_nodes=3).

set -euo pipefail

REGISTRY="europe-west2-docker.pkg.dev/charlier-sandbox-pdz1f/barclays"
NAMESPACE="kube-crawler"
TAG=$(date +%s)

NO_BUILD=false
SKIP_INFRA=false
SKIP_TERRAFORM=false
TERRAFORM_PLAN_ONLY=false

for arg in "$@"; do
  case $arg in
    --no-build)            NO_BUILD=true ;;
    --skip-infra)          SKIP_INFRA=true ;;
    --skip-terraform)      SKIP_TERRAFORM=true ;;
    --terraform-plan-only) TERRAFORM_PLAN_ONLY=true ;;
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

if [ "$SKIP_TERRAFORM" = false ]; then
  require_tool terraform
  require_tool gcloud
fi

# ─────────────────────────────────────────────────────────────────────────────
# 1. Terraform — provision GCP resources (VPC, Subnet, GKE cluster)
# ─────────────────────────────────────────────────────────────────────────────

TERRAFORM_DIR="$(cd "$(dirname "$0")" && pwd)/terraform"

if [ "$SKIP_TERRAFORM" = false ]; then
  log "Terraform: provisioning GCP infrastructure"

  # --- Authentication -------------------------------------------------------
  # Option 1: Service-account key file (preferred in CI).
  # Option 2: Active gcloud application-default credentials.
  if [ -n "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]; then
    if [ ! -f "${GOOGLE_APPLICATION_CREDENTIALS}" ]; then
      fail "GOOGLE_APPLICATION_CREDENTIALS is set but the file does not exist: ${GOOGLE_APPLICATION_CREDENTIALS}"
    fi
    log "Authenticating with service-account key: ${GOOGLE_APPLICATION_CREDENTIALS}"
    gcloud auth activate-service-account --key-file="${GOOGLE_APPLICATION_CREDENTIALS}" --quiet
    ok "service-account activated"
  else
    # Verify that *some* gcloud credentials are available.
    if ! gcloud auth application-default print-access-token >/dev/null 2>&1; then
      fail "No GCP credentials found. Set GOOGLE_APPLICATION_CREDENTIALS or run 'gcloud auth application-default login'."
    fi
    ok "using active gcloud application-default credentials"
  fi

  # --- Optional env-var overrides → TF_VAR_* --------------------------------
  if [ -n "${GOOGLE_PROJECT:-}" ]; then
    export TF_VAR_project_id="${GOOGLE_PROJECT}"
  fi
  if [ -n "${GOOGLE_REGION:-}" ]; then
    export TF_VAR_region="${GOOGLE_REGION}"
  fi
  if [ -n "${GOOGLE_ZONE:-}" ]; then
    export TF_VAR_zone="${GOOGLE_ZONE}"
  fi

  # --- Terraform init -------------------------------------------------------
  log "Terraform: initializing"
  terraform -chdir="${TERRAFORM_DIR}" init -input=false
  ok "terraform init"

  # --- Terraform plan -------------------------------------------------------
  log "Terraform: planning changes"
  terraform -chdir="${TERRAFORM_DIR}" plan -input=false -out=tfplan
  ok "terraform plan"

  # --- Terraform apply (unless --terraform-plan-only) -----------------------
  if [ "$TERRAFORM_PLAN_ONLY" = true ]; then
    log "--terraform-plan-only set, skipping apply"
  else
    log "Terraform: applying changes"
    terraform -chdir="${TERRAFORM_DIR}" apply -input=false -auto-approve tfplan
    ok "terraform apply"

    # --- Configure kubectl with the newly provisioned cluster ---------------
    TF_PROJECT=$(terraform -chdir="${TERRAFORM_DIR}" output -raw project)
    TF_ZONE=$(terraform -chdir="${TERRAFORM_DIR}" output -raw zone)
    TF_CLUSTER=$(terraform -chdir="${TERRAFORM_DIR}" output -raw cluster)

    log "Configuring kubectl for cluster ${TF_CLUSTER} (${TF_PROJECT} / ${TF_ZONE})"
    gcloud container clusters get-credentials "${TF_CLUSTER}" \
      --project="${TF_PROJECT}" \
      --zone="${TF_ZONE}" \
      --quiet
    ok "kubectl configured for ${TF_CLUSTER}"
  fi

else
  log "--skip-terraform set, skipping Terraform provisioning"
fi

# ─────────────────────────────────────────────────────────────────────────────
# 2. Build & push images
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
# 3. Infrastructure (postgres, redis, RBAC)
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
# 4. Apply static manifests (Services, ConfigMaps, etc.)
# ─────────────────────────────────────────────────────────────────────────────

log "Applying application manifests..."

kubectl apply -f k8s/chatbot/service.yaml
kubectl apply -f k8s/chatbot/configmap.yaml
ok "chatbot service + configmap"

# Apply orchestrator Service + ConfigMap (strip out the Deployment, tag it below)
kubectl apply -f k8s/orchestrator/deployment.yaml
ok "orchestrator service + configmap"

# ─────────────────────────────────────────────────────────────────────────────
# 5. Deploy applications with substituted image tags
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
# 6. Wait for rollouts
# ─────────────────────────────────────────────────────────────────────────────

log "Waiting for rollouts..."

kubectl rollout status deployment/chatbot-server    -n "${NAMESPACE}" --timeout=180s && ok "chatbot ready"
kubectl rollout status deployment/chat-orchestrator -n "${NAMESPACE}" --timeout=180s && ok "orchestrator ready"
kubectl rollout status deployment/kube-observer     -n "${NAMESPACE}" --timeout=180s && ok "observer ready"
kubectl rollout status deployment/incident-summarizer -n "${NAMESPACE}" --timeout=120s && ok "summarizer ready"

# ─────────────────────────────────────────────────────────────────────────────
# 7. Print status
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

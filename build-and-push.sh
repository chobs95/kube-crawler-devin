#!/bin/bash

REGISTRY="europe-west2-docker.pkg.dev/charlier-sandbox-pdz1f/barclays"
TAG=$(date +%s)

echo "Building and pushing Docker images to ${REGISTRY}"

# Build and push agent service
echo "Building agent service..."
podman build --platform=linux/amd64 -f agent.Dockerfile -t ${REGISTRY}/kube-crawler-agent:${TAG} .
echo "Pushing agent service..."
podman push ${REGISTRY}/kube-crawler-agent:${TAG}

# Build and push Chatbot service
echo "Building Chatbot service..."
podman build --no-cache --platform=linux/amd64 -f chatbot.Dockerfile -t ${REGISTRY}/kube-crawler-chatbot:${TAG} .
echo "Pushing Chatbot service..."
podman push ${REGISTRY}/kube-crawler-chatbot:${TAG}

echo "All images built and pushed successfully!"

# Deploy apps
kubectl apply -f k8s/chatbot/
kubectl apply -f k8s/agent/

# Update deployments with new image tags
CONFIG_HASH=$(shasum -a 256 nginx.conf | awk '{print $1}')
sed -e "s/__TAG__/${TAG}/g" -e "s/__CONFIG_HASH__/${CONFIG_HASH}/g" k8s/chatbot/deployment.yaml | kubectl apply -f -
sed "s/__TAG__/${TAG}/g" k8s/agent/deployment.yaml | kubectl apply -f -
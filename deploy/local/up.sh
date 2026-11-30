#!/usr/bin/env bash
# Build the image, load it into the local kind cluster, deploy, and expose the console on http://localhost:9305.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLUSTER="${CLUSTER:-platform-local}"
IMAGE=voice-agent:dev
PORT_CONTAINER=voice-agent-local-port-9305
NODE_PORT=30305
HOST_PORT=9305

cd "$ROOT"
docker build -t "$IMAGE" .
kind load docker-image "$IMAGE" --name "$CLUSTER"
NO_RESTART=1 "$ROOT/deploy/local/create-secret.sh"
kubectl apply -k deploy/overlays/local
# The tag is always :dev, so apply alone would not pick up a rebuilt image.
kubectl -n voice-agent rollout restart deployment/voice-agent
kubectl -n voice-agent rollout status deployment/voice-agent --timeout=180s

# Host port -> kind node NodePort, same pattern as the platform-local-port-930x containers.
NETWORK="$(docker inspect "$CLUSTER-control-plane" --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}')"
if [ -z "$(docker ps -aq -f "name=^${PORT_CONTAINER}$")" ]; then
  docker run -d --name "$PORT_CONTAINER" --restart unless-stopped --network "$NETWORK" \
    -p "127.0.0.1:${HOST_PORT}:${HOST_PORT}" alpine/socat:1.8.0.1 \
    "TCP-LISTEN:${HOST_PORT},fork,reuseaddr" "TCP:${CLUSTER}-control-plane:${NODE_PORT}" >/dev/null
elif [ -z "$(docker ps -q -f "name=^${PORT_CONTAINER}$")" ]; then
  docker start "$PORT_CONTAINER" >/dev/null
fi
echo "voice-agent is up: http://localhost:${HOST_PORT}"
echo "Once the real SARVAM_API_KEY is in .env, generate the line audio once: deploy/local/generate-lines.sh"

#!/usr/bin/env bash
# Postgres for the training corpus on the local kind cluster, reachable from the Mac at localhost:9306.
# Does not touch the voice-agent deployment. Creates POSTGRES_PASSWORD and DATABASE_URL in .env on first run (.env is git-ignored).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT/.env}"
CLUSTER="${CLUSTER:-platform-local}"
NS=voice-agent
PORT_CONTAINER=voice-agent-postgres-port-9306
NODE_PORT=30306
HOST_PORT=9306

[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE" >&2; exit 1; }
if ! grep -q '^POSTGRES_PASSWORD=.\+' "$ENV_FILE"; then
  printf '\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 16)" >> "$ENV_FILE"
fi
PW="$(grep '^POSTGRES_PASSWORD=' "$ENV_FILE" | tail -1 | cut -d= -f2-)"
if ! grep -q '^DATABASE_URL=.\+' "$ENV_FILE"; then
  printf 'DATABASE_URL=postgresql://voice_agent:%s@localhost:%s/voice_agent\n' "$PW" "$HOST_PORT" >> "$ENV_FILE"
fi

kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f -
kubectl -n "$NS" create secret generic voice-agent-postgres --from-literal=POSTGRES_PASSWORD="$PW" --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n "$NS" -f "$ROOT/deploy/overlays/local/postgres.yaml"
kubectl -n "$NS" rollout status statefulset/postgres --timeout=180s

NETWORK="$(docker inspect "$CLUSTER-control-plane" --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}')"
if [ -z "$(docker ps -aq -f "name=^${PORT_CONTAINER}$")" ]; then
  docker run -d --name "$PORT_CONTAINER" --restart unless-stopped --network "$NETWORK" \
    -p "127.0.0.1:${HOST_PORT}:${HOST_PORT}" alpine/socat:1.8.0.1 \
    "TCP-LISTEN:${HOST_PORT},fork,reuseaddr" "TCP:${CLUSTER}-control-plane:${NODE_PORT}" >/dev/null
elif [ -z "$(docker ps -q -f "name=^${PORT_CONTAINER}$")" ]; then
  docker start "$PORT_CONTAINER" >/dev/null
fi
echo "postgres is up: localhost:${HOST_PORT} (DATABASE_URL is in .env)"

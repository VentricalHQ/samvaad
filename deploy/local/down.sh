#!/usr/bin/env bash
# Removes the voice-agent namespace (including its PVC, so saved calls are deleted) and the port container.
set -euo pipefail
kubectl delete namespace voice-agent --ignore-not-found
docker rm -f voice-agent-local-port-9305 voice-agent-postgres-port-9306 >/dev/null 2>&1 || true
echo "voice-agent removed"

#!/usr/bin/env bash
# Builds the voice-agent-secrets Secret from the repo's .env. The Secret is never written to git.
# ENV_FILE=/path/to/file overrides the default (<repo>/.env).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT/.env}"
NS=voice-agent

[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE (copy .env.example to .env and set SARVAM_API_KEY)" >&2; exit 1; }

# Only the secret keys go into the Secret; everything else is in the ConfigMap.
SECRET_ENV="$(grep -E '^(SARVAM_API_KEY|VOICE_ID)=.+' "$ENV_FILE" || true)"
grep -q '^SARVAM_API_KEY=' <<<"$SECRET_ENV" || { echo "SARVAM_API_KEY is not set in $ENV_FILE" >&2; exit 1; }

kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f -
kubectl -n "$NS" create secret generic voice-agent-secrets \
  --from-env-file=<(printf '%s\n' "$SECRET_ENV") --dry-run=client -o yaml | kubectl apply -f -

# Env values from a Secret are only read when a pod starts. Restart if the app is already running
# (up.sh sets NO_RESTART=1 because it restarts the deployment itself after applying the manifests).
if [ -z "${NO_RESTART:-}" ] && kubectl -n "$NS" get deployment/voice-agent >/dev/null 2>&1; then
  kubectl -n "$NS" rollout restart deployment/voice-agent
  kubectl -n "$NS" rollout status deployment/voice-agent --timeout=180s
fi

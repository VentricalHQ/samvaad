#!/usr/bin/env bash
# One-off: generate the pre-recorded line audio inside the pod, onto the PVC (ASSETS_DIR=/data/assets/lines).
# Needs the real SARVAM_API_KEY in the Secret. Skips existing files, so it is safe to rerun.
# Uses the cloned voice when VOICE_ID is set in .env.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT/.env}"
ARGS=()
if [ -f "$ENV_FILE" ] && grep -qE '^VOICE_ID=.+' "$ENV_FILE"; then ARGS+=(--voice clone); fi
kubectl -n voice-agent exec deploy/voice-agent -- python scripts/generate_lines.py ${ARGS[@]+"${ARGS[@]}"} "$@"

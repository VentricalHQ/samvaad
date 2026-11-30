#!/bin/zsh
# Samvaad Suno on this Mac: Whisper large-v3-turbo (mlx-whisper) behind a websocket (scripts/suno_server.py). It warms the model before it listens.
#   ./scripts/suno_serve.sh                 ws://127.0.0.1:8095
#   HOST=0.0.0.0 ./scripts/suno_serve.sh    reachable from the kind pod as host.docker.internal:8095 (SUNO_URL on the voice agent)
# Needs /Users/ashwinpandey/sse/platform/.venv-suno (uv pip install mlx-whisper websockets numpy "onnx-asr[hub]" onnxruntime) and the models in the Hugging Face cache (offline after the first download).
set -e
ROOT=/Users/ashwinpandey/sse/platform
export HF_HUB_OFFLINE=${HF_HUB_OFFLINE:-1}
# engine: indic (default, IndicConformer) or whisper (comparison): ./scripts/suno_serve.sh --engine whisper
exec nice -n 5 $ROOT/.venv-suno/bin/python "$(dirname "$0")/suno_server.py" "$@"

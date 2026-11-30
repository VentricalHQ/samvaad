# syntax=docker/dockerfile:1
# Samvaad Suno (the listener) as an in-cluster service: IndicConformer (onnx-asr, ONNX Runtime) on the CPU, the model baked into the image (no volume, no hostPath, so the same
# manifest runs on kind and on EKS). Whisper (--engine whisper, suno 0.1.0) needs mlx / Apple silicon and is host-only: not in this image.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir "onnx-asr[hub]==0.12.0" onnxruntime numpy scipy websockets

# the model weights are fetched once, at build time (public Hugging Face repo, MIT per its metadata), into the image
ENV HF_HOME=/opt/hf
RUN python -c "import onnx_asr; onnx_asr.load_model('OpenVoiceOS/ai4bharat-indicconformer-hi-onnx', quantization=None, providers=['CPUExecutionProvider'])" \
    && chmod -R a+rX /opt/hf

COPY scripts/suno_server.py scripts/suno_text.py /app/
COPY THIRD_PARTY_NOTICES.md /app/THIRD_PARTY_NOTICES.md

# inside the container the server listens on all interfaces (the pod network); the Service is ClusterIP only
ENV SUNO_ENGINE=indic HF_HUB_OFFLINE=1 HOST=0.0.0.0 PORT=8095 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=2
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001
EXPOSE 8095
CMD ["python", "/app/suno_server.py"]

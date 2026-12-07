# syntax=docker/dockerfile:1

# --- operator console (React) ---
FROM node:20-alpine AS console
WORKDIR /build/console
COPY console/package.json console/package-lock.json ./
RUN npm ci
COPY console/ ./
RUN npm run build

# --- app ---
FROM python:3.15-slim

# The code finds content/ relative to the source tree by default (CONTENT_DIR / ASSETS_DIR override it),
# so the package is installed editable from /app/src and WORKDIR is /app.
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir -e .
COPY content ./content
COPY scripts ./scripts
COPY --from=console /build/console/dist /app/console-dist

# Training (per-call Samvaad training, train.run) runs in this image: scikit-learn, numpy, joblib and psycopg are in pyproject's base dependencies and `nice`
# is in coreutils. TRAINER_HOST=pod lets it change releases and the current model in the shared registry; a run anywhere else may only add experiment records.
ENV TRAINER_HOST=pod \
    CONSOLE_DIST=/app/console-dist \
    DATA_DIR=/data \
    PORT=8765 \
    HOST=0.0.0.0 \
    PYTHONUNBUFFERED=1

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /data && chown app /data
USER 10001
VOLUME /data
EXPOSE 8765
CMD ["python", "-m", "voice_agent"]

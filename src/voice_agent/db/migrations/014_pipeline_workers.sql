-- One row per pipeline worker (transcriber, labeller), touched every few seconds while it runs, so the API can say when a worker has died.
CREATE TABLE pipeline_workers (
    role    text PRIMARY KEY,
    status  text NOT NULL,
    beat_at timestamptz NOT NULL DEFAULT now()
);

-- Written only by train.registry (Track B): one row per trained model version. Optional for the corpus; nothing here references it.
CREATE TABLE IF NOT EXISTS model_runs (
    version     text PRIMARY KEY,               -- v1, v2, ...
    created_at  timestamptz NOT NULL,
    git_commit  text,
    status      text NOT NULL DEFAULT 'trained',  -- trained | backfilled
    is_current  boolean NOT NULL DEFAULT false,   -- what the pod's SHADOW_MODEL loads; at most one row
    record      jsonb NOT NULL                    -- full record: data snapshot, groups, params, benchmark metrics, latency, notes
);
CREATE UNIQUE INDEX IF NOT EXISTS model_runs_one_current ON model_runs (is_current) WHERE is_current;

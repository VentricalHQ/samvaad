-- Calls transcribed locally from the production Ozonetel recordings (source 'prod_ozonetel'), and the live progress of that pipeline.
ALTER TABLE source_calls ADD COLUMN quality text CHECK (quality IN ('good', 'average', 'bad'));
ALTER TABLE source_calls ADD COLUMN agent_tier text;   -- top / mid / low, by meetings booked in the selection window
ALTER TABLE source_calls ADD COLUMN agent_ref text;    -- a hash of the agent id (never the id itself)

CREATE TABLE pipeline_jobs (
    call_id      text PRIMARY KEY,                      -- po-<hash of the Mongo record id>; the id of the call in source_calls
    run_id       text NOT NULL,
    stage        text NOT NULL CHECK (stage IN ('queued', 'downloading', 'transcribing', 'labelling', 'done', 'failed')),
    record_ref   text NOT NULL,                         -- the Mongo _id, used only to fetch the audio URL
    lead_id      text,
    quality      text,
    agent_tier   text,
    agent_ref    text,
    duration_s   numeric,
    disposition  text,
    lead_stage   text,
    state        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    started_at   timestamptz,
    finished_at  timestamptz,
    error        text
);
CREATE INDEX pipeline_jobs_stage ON pipeline_jobs (run_id, stage);

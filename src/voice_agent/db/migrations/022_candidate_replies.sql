-- (named writer_reply_candidates: the corpus migration 001 already owns a table candidate_replies)
-- Replies the writer spoke on a call, kept for review (TECH-91): approve (optionally edited) or reject. Idempotent.
CREATE TABLE IF NOT EXISTS writer_reply_candidates (
    id               text PRIMARY KEY,
    call_id          text,
    turn_index       integer,
    persona          text,
    label            text,
    customer_text    text,
    reply_text       text NOT NULL,
    original_text    text,
    writer           text,
    pending_question text,
    status           text NOT NULL DEFAULT 'pending',
    created_at       timestamptz NOT NULL DEFAULT now(),
    decided_by       text,
    decided_at       timestamptz,
    reason           text,
    audio_url        text
);
CREATE INDEX IF NOT EXISTS writer_reply_candidates_status ON writer_reply_candidates (status, created_at DESC);

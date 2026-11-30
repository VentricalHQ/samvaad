-- Written by objections.PgBackend (Track A): the replies library that used to live in DATA_DIR/objections.json, objections_audit.jsonl and
-- objections_seeded.json. The JSON files stay on the volume as a read-only backup; the first start with DATABASE_URL imports them once.
CREATE TABLE IF NOT EXISTS library_items (
    id          text PRIMARY KEY,
    position    bigserial,                        -- insertion order (the Q&A topics are listed in the order they were added)
    type        text NOT NULL,                    -- an objection type, an intent, or a Q&A topic
    kind        text NOT NULL,                    -- example | negative | rebuttal | reassure
    text        text NOT NULL,
    status      text NOT NULL,                    -- approved | suggested | rejected
    flows       jsonb NOT NULL,
    created_by  text NOT NULL,                    -- the source: seed, console, ai, real_call
    updated_at  text,
    script      text,                             -- the script major version this row belongs to (NULL: every version)
    defer       boolean NOT NULL DEFAULT false,   -- a Q&A answer that only defers to the expert
    call_id     text,
    original_text text,                           -- what was written before it was put into the bot's Hindi
    reason      text,
    extra       jsonb NOT NULL DEFAULT '{}'       -- every other field of a suggestion (turn_index, context, finding, detected, effect...)
);
CREATE INDEX IF NOT EXISTS library_items_type_kind ON library_items (type, kind);

CREATE TABLE IF NOT EXISTS library_audit (
    id          bigserial PRIMARY KEY,
    at          text NOT NULL,                    -- as written by the library (ISO time)
    action      text NOT NULL,                    -- seed | add | update | delete | migrate
    item_id     text NOT NULL,
    by          text,
    before      jsonb,
    after       jsonb
);
CREATE INDEX IF NOT EXISTS library_audit_item ON library_audit (item_id);

-- the seed rows already applied (each row once per deployment), plus '__json_imported__' once the JSON files were imported
CREATE TABLE IF NOT EXISTS library_seeded (key text PRIMARY KEY);

-- The training corpus: real calls imported from MongoDB, their turns, and the labels put on customer turns.
-- Keys: a call is call_id; a turn is (call_id, idx), idx = the turn's position in the call's original transcript (0-based).

CREATE TABLE source_calls (
    call_id             text PRIMARY KEY,
    lead_id             text,
    source              text NOT NULL,          -- the Mongo collection the call came from
    lead_classification text,                   -- Hot / Moderate / Cold
    lead_score          numeric,
    qa_completeness     numeric,
    pitch_sop_score     numeric,
    stage               text,
    duration_s          numeric,
    call_type           text,
    meta                jsonb NOT NULL DEFAULT '{}',   -- everything else; customer_name lives only here
    imported_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE call_turns (
    call_id   text NOT NULL REFERENCES source_calls ON DELETE CASCADE,
    idx       integer NOT NULL,
    start_s   numeric,
    end_s     numeric,
    speaker   text,                              -- the transcript's label without any name: Agent, Customer, Speaker 1, ...
    role      text NOT NULL CHECK (role IN ('agent', 'customer', 'other')),
    text      text NOT NULL,                     -- PII-scrubbed
    text_en   text,                              -- PII-scrubbed
    sentiment text,
    PRIMARY KEY (call_id, idx)
);

CREATE TABLE turn_labels (
    call_id    text NOT NULL,
    idx        integer NOT NULL,
    label      text NOT NULL,                    -- an objection type, an intent id or a question topic (the library ids)
    label_kind text NOT NULL CHECK (label_kind IN ('objection', 'intent', 'question')),
    source     text NOT NULL CHECK (source IN ('llm', 'human', 'parser')),
    confidence real,
    model      text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (call_id, idx, label_kind, source),
    FOREIGN KEY (call_id, idx) REFERENCES call_turns ON DELETE CASCADE
);

-- The human caller's reply to a customer turn, kept as a candidate rebuttal (or answer) until someone decides it goes to Review.
CREATE TABLE candidate_replies (
    call_id       text NOT NULL,
    idx           integer NOT NULL,              -- the customer turn being answered
    kind          text NOT NULL CHECK (kind IN ('objection', 'question')),
    type          text NOT NULL,                 -- objection type or question topic
    reply_idx     integer NOT NULL,              -- the agent turn that answered
    reply_text    text NOT NULL,                 -- PII-scrubbed
    outcome_after text NOT NULL,                 -- recovered / lost
    model         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (call_id, idx, kind),
    FOREIGN KEY (call_id, idx) REFERENCES call_turns ON DELETE CASCADE
);

-- Which calls the labelling run has finished (a call with no objections or questions still counts), and what it cost.
CREATE TABLE call_analyses (
    call_id    text PRIMARY KEY REFERENCES source_calls ON DELETE CASCADE,
    outcome    text,
    model      text,
    cost_inr   numeric,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX turn_labels_label ON turn_labels (label_kind, label);
CREATE INDEX call_turns_role ON call_turns (role);

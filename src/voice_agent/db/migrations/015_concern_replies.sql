-- What the agent answered to each customer objection or question in the training calls, and whether the customer was satisfied (built offline by the script track, masked text).
CREATE TABLE concern_replies (
    call_id      text    NOT NULL,   -- training_calls.call_id
    turn_idx     integer NOT NULL,   -- call_turns.idx of the customer's concern turn
    concern_kind text    NOT NULL,   -- 'objection' | 'question'
    topic        text    NOT NULL,   -- turn_labels label, e.g. price, price_total, trust, think_later
    concern_text text    NOT NULL,   -- masked
    reply_text   text    NOT NULL,   -- masked, the next agent turn
    reply_acts   jsonb   NOT NULL DEFAULT '[]',  -- agent_act labels on the reply turn
    satisfied    boolean NOT NULL,
    reason       text    NOT NULL,   -- 'moved on' | 'repeated' | 'annoyed' | 'negative' | 'call ended'
    lead_class   text,               -- Hot | Moderate | Cold
    agent_tier   text,               -- 'top' | 'other'
    call_kind    text,               -- tele_fresh | tele_followup
    source       text    NOT NULL DEFAULT 'training_calls',
    built_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (call_id, turn_idx)
);
CREATE INDEX concern_replies_topic_sat ON concern_replies (topic, satisfied);

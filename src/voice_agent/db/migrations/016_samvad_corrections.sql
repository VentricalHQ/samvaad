-- Written by the app (Track B): people correct Samvad's reading of a bot call; a reviewer approves or rejects each one. Only approved rows feed training.
CREATE TABLE IF NOT EXISTS samvad_corrections (
    id           uuid PRIMARY KEY,
    call_id      text NOT NULL,
    turn_index   integer NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('move', 'intent')),
    bot_line     text,                 -- move: the line the bot said
    samvad_line  text,                 -- move: the line Samvad would have said
    right_line   text,                 -- move: the line that was right
    right_label  text,                 -- intent: the right label of the customer's remark
    note         text,
    created_by   text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_by  text,
    reviewed_at  timestamptz,
    context      jsonb NOT NULL DEFAULT '{}'::jsonb   -- what the models would have seen: label, summary, prev_line, script table, the customer's text
);
CREATE INDEX IF NOT EXISTS samvad_corrections_status ON samvad_corrections (status, created_at DESC);

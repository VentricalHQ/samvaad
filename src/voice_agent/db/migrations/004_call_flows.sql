-- One row per labelled call: the order of topics the customer's turns went through, derived from turn_labels (no model call).
CREATE TABLE call_flows (
    call_id             text PRIMARY KEY REFERENCES source_calls ON DELETE CASCADE,
    flow                jsonb NOT NULL,      -- [{idx, t: "slot:bill" | "question:price_total" | ..., k: "main" | "branch", returned: bool (branches only)}]
    n_branches          integer NOT NULL,
    returned            jsonb NOT NULL,      -- one boolean per branch, in order: did the call get back to a main-thread slot afterwards
    outcome             text,                -- the sheet's stage
    lead_classification text,
    built_at            timestamptz NOT NULL DEFAULT now()
);

-- What the labelling of the prod batches has cost (estimated from token counts), so the budget guard holds across restarts and the API can show it.
CREATE TABLE pipeline_spend (
    id         bigserial PRIMARY KEY,
    batch      integer,
    inr        numeric NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

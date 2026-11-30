-- Written by leads (Track A): leads made by the bot itself, for now the owner of a house a tenant called about ("owner_referral"). Operational data (a
-- name and a phone number): never part of the training corpus, never exported.
CREATE TABLE IF NOT EXISTS leads (
    lead_id           text PRIMARY KEY,
    name              text,
    phone             text,
    address           text,
    city              text,
    pincode           text,
    source            text NOT NULL,                 -- owner_referral
    referred_by       text,                          -- the lead whose call it came from
    created_from_call text,
    status            text NOT NULL DEFAULT 'new',
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS leads_one_per_call_and_source ON leads (created_from_call, source) WHERE created_from_call IS NOT NULL;
CREATE INDEX IF NOT EXISTS leads_source ON leads (source, created_at DESC);

-- Settings page (TECH-92): the server-wide defaults a new call starts with (per-call options still override), and an append-only audit log. Idempotent.
CREATE TABLE IF NOT EXISTS app_settings (
    key         text PRIMARY KEY,
    value       jsonb NOT NULL,
    updated_by  text,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS app_settings_audit (
    id          bigserial PRIMARY KEY,
    key         text NOT NULL,
    old         jsonb,
    new         jsonb,
    by          text,
    at          timestamptz NOT NULL DEFAULT now()
);

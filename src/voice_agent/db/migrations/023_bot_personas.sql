-- Bots tab (TECH-92): the bot personas, versioned like the script store. Seeded from content/personas/*.yaml as 1.0.0 (stable, live) on first start. Idempotent.
CREATE TABLE IF NOT EXISTS bot_personas (
    id          text NOT NULL,
    version     text NOT NULL,
    status      text NOT NULL DEFAULT 'candidate',
    is_live     boolean NOT NULL DEFAULT false,
    content     jsonb NOT NULL,
    note        text,
    by          text,
    bump_reason text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);
CREATE UNIQUE INDEX IF NOT EXISTS bot_personas_one_live ON bot_personas (id) WHERE is_live;

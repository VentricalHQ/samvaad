-- Written by script_store (Track A): every saved version of the bot's script. A version is never changed after it is written; an edit
-- inserts a new row. The line content is what content/lead_qualification.yaml holds under `lines` and `faq` (variants per mood).
CREATE TABLE IF NOT EXISTS script_versions (
    version     text PRIMARY KEY,                          -- semver: 1.0.0, 1.0.1, 1.1.0, 2.0.0
    parent      text REFERENCES script_versions(version),  -- the version this one was edited from (NULL for a seed or an import)
    content     jsonb NOT NULL,                            -- {"lines": [...], "faq": [...]}
    hash        text NOT NULL,                             -- content hash (script_version.script_info), the one calls are stamped with
    note        text NOT NULL DEFAULT '',
    author      text NOT NULL DEFAULT '',
    changes     jsonb NOT NULL DEFAULT '[]',               -- what the edit changed, with the original text of anything translated
    created_at  timestamptz NOT NULL DEFAULT now(),
    is_live     boolean NOT NULL DEFAULT false             -- the version new calls use; at most one row
);
-- (at most one live row PER PERSONA: the unique index is in 019_script_live_per_persona.sql; it was one live row in total before personas)
-- why each version got its number (semver: the server decides the bump from the change set)
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS bump_reason text NOT NULL DEFAULT '';
-- what the script speaks and how other languages are handled: metadata, not content (not part of the hash, and set on existing versions)
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS languages jsonb NOT NULL DEFAULT '{}';
-- where a version stands: draft, candidate, stable, deprecated ('' = not set yet: the store sets it on its next start). Metadata, not content.
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT '';
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS status_note text NOT NULL DEFAULT '';
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS status_by text NOT NULL DEFAULT '';
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS status_at timestamptz;

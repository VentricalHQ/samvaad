-- Live is per persona AND family (TECH-77): the SOP script and our own script of a persona are live side by side. `family` is at the top of the script's content
-- (none = own). Idempotent.
DROP INDEX IF EXISTS script_versions_one_live_per_persona;
CREATE UNIQUE INDEX IF NOT EXISTS script_versions_one_live_per_family ON script_versions ((COALESCE(content->>'persona', 'pari')), (COALESCE(content->>'family', 'own'))) WHERE is_live;

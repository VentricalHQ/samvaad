-- Live is per persona (TECH-90): one live script for Pari and one for Rohit at the same time. The old index allowed ONE live row in total, so making Rohit's script live
-- failed while Pari's was live. The persona is `persona` at the top of the script's content (none = pari). Idempotent. (The per-persona unique index this once created is
-- replaced by 020's per-persona-and-family one.)
DROP INDEX IF EXISTS script_versions_one_live;

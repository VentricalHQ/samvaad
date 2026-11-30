-- Replies by persona: NULL = shared (gender-neutral, any persona may say it); a value = that persona only. The rows below are written in the feminine
-- (platform-cc's scan, data/exports/library_feminine_rohit.tsv), so they belong to pari; their masculine copies for rohit are added only once approved.
ALTER TABLE library_items ADD COLUMN IF NOT EXISTS persona text;
UPDATE library_items SET persona = 'pari' WHERE persona IS NULL AND id IN ('6810a55c24de','68b8faf6b5a4','bfd14adeefcd','1d488a6e2cd8','e460526a79ed','e9853b5936ad','f803046f24ea','42628d506ba1','547994bc8de5','a0cfff8a859e','1506a909d818','54b8ed6bbd1d','6f7b41f267d6','d0b23d4470f9','d2b8b527eeb1');

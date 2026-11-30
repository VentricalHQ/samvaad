-- What kind of call this is, so we only train on tele-calls (set by ingest.call_kind, no model involved):
--   tele_fresh / tele_followup: telephone calls (the typed ones, and the sheet's 347 fresh calls)
--   in_person: meeting or visit recordings (stage Meeting Done / Booking / Order Confirmed, or longer than 15 minutes)
--   non_sales: not connected, or too few turns to learn from
--   unknown: untyped and short or without a stage
-- The labelling never touches in_person, non_sales or unknown.
ALTER TABLE source_calls ADD COLUMN call_kind text
    CHECK (call_kind IN ('tele_fresh', 'tele_followup', 'in_person', 'non_sales', 'unknown'));
CREATE INDEX source_calls_call_kind ON source_calls (call_kind);
CREATE VIEW training_calls AS SELECT * FROM source_calls WHERE call_kind IN ('tele_fresh', 'tele_followup');

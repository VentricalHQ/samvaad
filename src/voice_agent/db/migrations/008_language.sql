-- The call's language (set by ingest.language, no model): hi (Hindi / Hinglish), mixed-mr, mr (Marathi). We do not train on Marathi, and the
-- training_calls view now also requires language = 'hi' (a call whose language is not set yet is left out).
ALTER TABLE source_calls ADD COLUMN language text CHECK (language IN ('hi', 'mixed-mr', 'mr'));
CREATE INDEX source_calls_language ON source_calls (language);
DROP VIEW training_calls;
CREATE VIEW training_calls AS SELECT * FROM source_calls WHERE call_kind IN ('tele_fresh', 'tele_followup') AND language = 'hi';

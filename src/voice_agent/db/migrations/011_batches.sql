-- The prod-recording pipeline runs in batches (1..5): each is transcribed, masked and labelled before the next starts.
-- transcribed_at: when the masked transcript was stored (the job then waits in 'labelling' until Sarvam has labelled it, and becomes 'done').
ALTER TABLE pipeline_jobs ADD COLUMN batch integer;
ALTER TABLE pipeline_jobs ADD COLUMN transcribed_at timestamptz;
CREATE INDEX pipeline_jobs_batch ON pipeline_jobs (batch, stage);

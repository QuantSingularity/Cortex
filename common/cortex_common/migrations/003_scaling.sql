-- Idempotent feature history: one value per entity, feature and event time.
DELETE FROM feature_values WHERE id NOT IN (
    SELECT MAX(id) FROM feature_values
    GROUP BY feature_group, entity_id, feature_name, event_timestamp
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_feature_value
    ON feature_values (feature_group, entity_id, feature_name, event_timestamp);

-- Lets several scheduler replicas share schedules and detect dead jobs.
ALTER TABLE scheduled_triggers ADD COLUMN IF NOT EXISTS next_run_at TIMESTAMPTZ;
ALTER TABLE retraining_jobs ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ;

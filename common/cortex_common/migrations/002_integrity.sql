-- Integrity rules, plus a repair of any rows that already break them.

ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS artifact_sha256 VARCHAR(64);
ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS feature_names JSONB;
ALTER TABLE model_deployments ADD COLUMN IF NOT EXISTS artifact_sha256 VARCHAR(64);
ALTER TABLE model_deployments ADD COLUMN IF NOT EXISTS feature_names JSONB;

-- Earlier releases created some of these columns as JSON.
ALTER TABLE model_deployments ALTER COLUMN config TYPE JSONB USING config::jsonb;
ALTER TABLE reference_distributions ALTER COLUMN samples TYPE JSONB USING samples::jsonb;

UPDATE model_deployments SET framework = 'mock' WHERE framework IS NULL;

-- One production version per model: keep the most recently updated one.
UPDATE model_versions SET stage = 'archived'
WHERE stage = 'production' AND id NOT IN (
    SELECT DISTINCT ON (model_name) id FROM model_versions
    WHERE stage = 'production'
    ORDER BY model_name, updated_at DESC, id DESC
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_production_version
    ON model_versions (model_name) WHERE stage = 'production';

-- One active deployment per model.
UPDATE model_deployments SET is_active = FALSE
WHERE is_active AND id NOT IN (
    SELECT DISTINCT ON (model_name) id FROM model_deployments
    WHERE is_active
    ORDER BY model_name, deployed_at DESC, id DESC
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_active_deployment
    ON model_deployments (model_name) WHERE is_active;

-- One reference distribution per model, version and feature.
DELETE FROM reference_distributions WHERE id NOT IN (
    SELECT DISTINCT ON (model_name, version, feature_name) id
    FROM reference_distributions
    ORDER BY model_name, version, feature_name, updated_at DESC, id DESC
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_reference
    ON reference_distributions (model_name, version, feature_name);

-- One unfinished retraining job per model.
UPDATE retraining_jobs
SET status = 'failed', completed_at = NOW(), error_message = 'interrupted by upgrade'
WHERE status IN ('pending', 'running');
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_active_job
    ON retraining_jobs (model_name) WHERE status IN ('pending', 'running');

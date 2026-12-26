"""ORM models. The schema itself is owned by the SQL files in migrations/."""

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp() -> Column:
    return Column(DateTime(timezone=True), default=utcnow)


class Base(DeclarativeBase):
    pass


class FeatureGroup(Base):
    __tablename__ = "feature_groups"
    id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False)
    description = Column(Text)
    tags = Column(JSONB, default=dict)
    created_at = _timestamp()
    updated_at = _timestamp()


class FeatureDefinition(Base):
    __tablename__ = "feature_definitions"
    id = Column(Integer, primary_key=True)
    feature_group = Column(String(128), nullable=False)
    name = Column(String(128), nullable=False)
    dtype = Column(String(64), nullable=False)
    description = Column(Text)
    default_value = Column(Text)
    tags = Column(JSONB, default=dict)
    created_at = _timestamp()


class FeatureValue(Base):
    __tablename__ = "feature_values"
    id = Column(BigInteger, primary_key=True)
    feature_group = Column(String(128), nullable=False)
    entity_id = Column(String(256), nullable=False)
    feature_name = Column(String(128), nullable=False)
    feature_value = Column(Text)
    event_timestamp = Column(DateTime(timezone=True), nullable=False)
    created_at = _timestamp()


class RegisteredModel(Base):
    __tablename__ = "registered_models"
    id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False)
    description = Column(Text)
    tags = Column(JSONB, default=dict)
    created_at = _timestamp()
    updated_at = _timestamp()


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id = Column(Integer, primary_key=True)
    model_name = Column(String(128), nullable=False)
    version = Column(String(64), nullable=False)
    stage = Column(String(32), nullable=False, default="staging")
    artifact_uri = Column(Text, nullable=False)
    artifact_sha256 = Column(String(64))
    feature_names = Column(JSONB)
    framework = Column(String(64))
    python_version = Column(String(16))
    description = Column(Text)
    tags = Column(JSONB, default=dict)
    metrics = Column(JSONB, default=dict)
    params = Column(JSONB, default=dict)
    created_at = _timestamp()
    updated_at = _timestamp()


class ModelMetricsHistory(Base):
    __tablename__ = "model_metrics_history"
    id = Column(BigInteger, primary_key=True)
    model_name = Column(String(128), nullable=False)
    version = Column(String(64), nullable=False)
    metric_name = Column(String(128), nullable=False)
    metric_value = Column(Float, nullable=False)
    step = Column(Integer, default=0)
    timestamp = _timestamp()


class ModelDeployment(Base):
    __tablename__ = "model_deployments"
    id = Column(Integer, primary_key=True)
    model_name = Column(String(128), nullable=False)
    version = Column(String(64), nullable=False)
    artifact_uri = Column(Text, nullable=False)
    artifact_sha256 = Column(String(64))
    feature_names = Column(JSONB)
    framework = Column(String(64), nullable=False)
    is_active = Column(Boolean, default=True)
    config = Column(JSONB, default=dict)
    deployed_at = _timestamp()
    updated_at = _timestamp()


class PredictionLog(Base):
    __tablename__ = "prediction_logs"
    id = Column(Integer, primary_key=True)
    model_name = Column(String(128), nullable=False)
    version = Column(String(64), nullable=False)
    input_hash = Column(String(64))
    latency_ms = Column(Integer)
    status = Column(String(16), default="success")
    predicted_at = _timestamp()


class ReferenceDistribution(Base):
    __tablename__ = "reference_distributions"
    id = Column(Integer, primary_key=True)
    model_name = Column(String(128), nullable=False)
    version = Column(String(64), nullable=False)
    feature_name = Column(String(128), nullable=False)
    samples = Column(JSONB, nullable=False)
    sample_count = Column(Integer, default=0)
    created_at = _timestamp()
    updated_at = _timestamp()


class DriftReport(Base):
    __tablename__ = "drift_reports"
    id = Column(BigInteger, primary_key=True)
    model_name = Column(String(128), nullable=False)
    version = Column(String(64), nullable=False)
    feature_name = Column(String(128), nullable=False)
    test_type = Column(String(32), nullable=False)
    statistic = Column(Float, nullable=False)
    p_value = Column(Float)
    psi_score = Column(Float)
    drift_detected = Column(Boolean, nullable=False, default=False)
    threshold = Column(Float, nullable=False)
    sample_size = Column(Integer)
    reported_at = _timestamp()


class RetrainingJob(Base):
    __tablename__ = "retraining_jobs"
    id = Column(BigInteger, primary_key=True)
    model_name = Column(String(128), nullable=False)
    trigger_type = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, default="pending")
    triggered_at = _timestamp()
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    heartbeat_at = _timestamp()
    error_message = Column(Text)
    metadata_ = Column("metadata", JSONB, default=dict)


class ScheduledTrigger(Base):
    __tablename__ = "scheduled_triggers"
    id = Column(Integer, primary_key=True)
    model_name = Column(String(128), unique=True, nullable=False)
    cron_expr = Column(String(64), nullable=False)
    enabled = Column(String(8), default="true")
    next_run_at = Column(DateTime(timezone=True))
    created_at = _timestamp()
    updated_at = _timestamp()

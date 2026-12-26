from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from cortex_common.types import FiniteFloat, Name, Sha256, Version
from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisteredModelCreate(BaseModel):
    name: Name
    description: Optional[str] = None
    tags: Dict[str, Any] = Field(default_factory=dict)


class RegisteredModelResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    name: str
    description: Optional[str]
    tags: Dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ModelVersionCreate(BaseModel):
    version: Version
    artifact_uri: str = Field(..., min_length=1)
    artifact_sha256: Optional[Sha256] = None
    feature_names: Optional[List[Name]] = Field(None, min_length=1)
    framework: Optional[Literal["sklearn", "xgboost", "mock"]] = None
    python_version: Optional[str] = None
    description: Optional[str] = None
    tags: Dict[str, Any] = Field(default_factory=dict)
    metrics: Dict[str, FiniteFloat] = Field(default_factory=dict)
    params: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("feature_names")
    @classmethod
    def unique_names(cls, value):
        if value and len(set(value)) != len(value):
            raise ValueError("feature_names must be unique")
        return value


class ModelVersionUpdate(BaseModel):
    stage: Optional[Literal["staging", "production", "archived"]] = None
    description: Optional[str] = None
    tags: Optional[Dict[str, Any]] = None
    metrics: Optional[Dict[str, FiniteFloat]] = None


class ModelVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    model_name: str
    version: str
    stage: str
    artifact_uri: str
    artifact_sha256: Optional[str]
    feature_names: Optional[List[str]]
    framework: Optional[str]
    python_version: Optional[str]
    description: Optional[str]
    tags: Dict[str, Any]
    metrics: Dict[str, Any]
    params: Dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ArtifactResponse(BaseModel):
    artifact_uri: str
    artifact_sha256: str


class MetricLogRequest(BaseModel):
    metric_name: str = Field(..., min_length=1, max_length=128)
    metric_value: FiniteFloat
    step: int = 0


class MetricHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    metric_name: str
    metric_value: float
    step: int
    timestamp: datetime

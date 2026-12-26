from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from cortex_common.types import EntityId, Name
from pydantic import BaseModel, ConfigDict, Field


class FeatureGroupCreate(BaseModel):
    name: Name
    description: Optional[str] = None
    tags: Dict[str, Any] = Field(default_factory=dict)


class FeatureGroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str]
    tags: Dict[str, Any]
    created_at: datetime


class FeatureDefinitionCreate(BaseModel):
    name: Name
    dtype: Literal["float", "int", "string", "bool"]
    description: Optional[str] = None
    default_value: Optional[str] = None
    tags: Dict[str, Any] = Field(default_factory=dict)


class FeatureDefinitionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    feature_group: str
    name: str
    dtype: str
    description: Optional[str]
    created_at: datetime


class FeatureWriteRequest(BaseModel):
    entity_id: EntityId
    features: Dict[str, Any] = Field(..., min_length=1)
    event_timestamp: Optional[datetime] = None


class FeatureReadRequest(BaseModel):
    entity_ids: List[EntityId] = Field(..., max_length=1000)
    feature_names: Optional[List[str]] = None


class FeatureReadResponse(BaseModel):
    entity_id: str
    features: Dict[str, Any]
    retrieved_at: datetime


class TrainingRow(BaseModel):
    entity_id: EntityId
    timestamp: datetime


class TrainingDataRequest(BaseModel):
    rows: List[TrainingRow] = Field(..., min_length=1, max_length=10_000)
    feature_names: Optional[List[Name]] = Field(None, min_length=1)
    max_age_seconds: Optional[int] = Field(None, gt=0, le=100 * 365 * 24 * 3600)
    exclude_late_arrivals: bool = False

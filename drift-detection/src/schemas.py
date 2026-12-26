from datetime import datetime
from typing import List, Optional

from cortex_common.types import FiniteFloat, Name, Version
from pydantic import BaseModel, ConfigDict, Field

from .detector import KS_P_VALUE_THRESHOLD, MIN_SAMPLES, PSI_HIGH_THRESHOLD


class ReferenceUploadRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: Name
    version: Version
    feature_name: Name
    samples: List[FiniteFloat] = Field(..., min_length=MIN_SAMPLES, max_length=100_000)


class ReferenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    model_name: str
    version: str
    feature_name: str
    sample_count: int
    created_at: datetime


class DriftCheckRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: Name
    version: Version
    feature_name: Name
    current_samples: List[FiniteFloat] = Field(
        ..., min_length=MIN_SAMPLES, max_length=100_000
    )
    ks_threshold: float = Field(KS_P_VALUE_THRESHOLD, gt=0, lt=1)
    psi_threshold: FiniteFloat = Field(PSI_HIGH_THRESHOLD, gt=0)


class DriftReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    model_name: str
    version: str
    feature_name: str
    test_type: str
    statistic: float
    p_value: Optional[float]
    psi_score: Optional[float]
    drift_detected: bool
    threshold: float
    sample_size: Optional[int]
    reported_at: datetime

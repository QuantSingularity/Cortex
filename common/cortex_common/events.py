"""The single message format of the cortex.features topic."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .types import EntityId, Name, Version


class InvalidEvent(ValueError):
    """A message that can never be processed and should be skipped."""


class FeatureEvent(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    feature_group: Name
    entity_id: EntityId
    features: Dict[str, Any] = Field(..., min_length=1)
    model_name: Optional[Name] = None
    version: Optional[Version] = None
    event_timestamp: Optional[datetime] = None


def as_utc(value: Optional[datetime]) -> datetime:
    """Default to now, and read a timestamp without a zone as UTC."""
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def parse_event(raw: Union[bytes, str, Dict[str, Any]]) -> FeatureEvent:
    """Parse a message, including the one-feature-per-message form of SDK 0.1."""
    try:
        data = raw if isinstance(raw, dict) else json.loads(raw)
        if not isinstance(data, dict):
            raise InvalidEvent("event is not a JSON object")
        if "features" not in data and "feature_name" in data and "value" in data:
            data = {**data, "features": {data["feature_name"]: data["value"]}}
            if data.get("version") == "latest":
                data["version"] = None
        return FeatureEvent.model_validate(data)
    except (ValidationError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidEvent(str(exc)) from exc

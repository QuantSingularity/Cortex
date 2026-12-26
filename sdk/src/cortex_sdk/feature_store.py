"""Client for the feature store."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from ._http import BaseClient, segment


def _isoformat(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else value


class FeatureStoreClient(BaseClient):
    def create_group(
        self, name: str, description: str = "", tags: Optional[Dict] = None
    ) -> dict:
        body = {"name": name, "description": description, "tags": tags or {}}
        return self._request("POST", "/feature-groups/", json=body)

    def list_groups(self) -> List[dict]:
        return self._request("GET", "/feature-groups/")

    def get_group(self, name: str) -> dict:
        return self._request("GET", f"/feature-groups/{segment(name)}")

    def delete_group(self, name: str) -> None:
        self._request("DELETE", f"/feature-groups/{segment(name)}")

    def add_feature_definition(
        self,
        group_name: str,
        feature_name: str,
        dtype: str = "float",
        description: str = "",
    ) -> dict:
        body = {"name": feature_name, "dtype": dtype, "description": description}
        path = f"/feature-groups/{segment(group_name)}/features"
        return self._request("POST", path, json=body)

    @staticmethod
    def _push_body(
        entity_id: str,
        features: Dict[str, Any],
        event_timestamp: Optional[datetime],
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {"entity_id": entity_id, "features": features}
        if event_timestamp:
            body["event_timestamp"] = event_timestamp.isoformat()
        return body

    def push(
        self,
        group_name: str,
        entity_id: str,
        features: Dict[str, Any],
        event_timestamp: Optional[datetime] = None,
    ) -> dict:
        """Write feature values to the online and offline stores."""
        body = self._push_body(entity_id, features, event_timestamp)
        path = f"/features/{segment(group_name)}/push"
        return self._request("POST", path, json=body)

    async def apush(
        self,
        group_name: str,
        entity_id: str,
        features: Dict[str, Any],
        event_timestamp: Optional[datetime] = None,
    ) -> dict:
        body = self._push_body(entity_id, features, event_timestamp)
        path = f"/features/{segment(group_name)}/push"
        return await self._arequest("POST", path, json=body)

    def get(
        self,
        group_name: str,
        entity_ids: List[str],
        feature_names: Optional[List[str]] = None,
    ) -> List[dict]:
        """Latest values from the online store."""
        body = {"entity_ids": entity_ids, "feature_names": feature_names}
        return self._request("POST", f"/online/{segment(group_name)}/get", json=body)

    async def aget(
        self,
        group_name: str,
        entity_ids: List[str],
        feature_names: Optional[List[str]] = None,
    ) -> List[dict]:
        body = {"entity_ids": entity_ids, "feature_names": feature_names}
        path = f"/online/{segment(group_name)}/get"
        return await self._arequest("POST", path, json=body)

    def get_training_data(
        self,
        group_name: str,
        rows: List[Dict[str, Any]],
        feature_names: Optional[List[str]] = None,
        max_age_seconds: Optional[int] = None,
        exclude_late_arrivals: bool = False,
    ) -> List[dict]:
        """Point-in-time features for rows of {entity_id, timestamp}."""
        body = {
            "rows": [
                {**row, "timestamp": _isoformat(row["timestamp"])} for row in rows
            ],
            "feature_names": feature_names,
            "max_age_seconds": max_age_seconds,
            "exclude_late_arrivals": exclude_late_arrivals,
        }
        path = f"/features/{segment(group_name)}/training-data"
        return self._request("POST", path, json=body)

    def get_history(
        self,
        group_name: str,
        entity_id: str,
        feature_name: Optional[str] = None,
        limit: int = 100,
    ) -> List[dict]:
        """Historical values from the offline store."""
        params: Dict[str, Any] = {"entity_id": entity_id, "limit": limit}
        if feature_name:
            params["feature_name"] = feature_name
        path = f"/features/{segment(group_name)}/history"
        return self._request("GET", path, params=params)

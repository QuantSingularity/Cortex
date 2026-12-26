"""Client for the model registry."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ._http import BaseClient, segment


class ModelRegistryClient(BaseClient):
    def create_model(
        self, name: str, description: str = "", tags: Optional[Dict] = None
    ) -> dict:
        body = {"name": name, "description": description, "tags": tags or {}}
        return self._request("POST", "/models/", json=body)

    def list_models(self) -> List[dict]:
        return self._request("GET", "/models/")

    def get_model(self, name: str) -> dict:
        return self._request("GET", f"/models/{segment(name)}")

    def delete_model(self, name: str) -> None:
        self._request("DELETE", f"/models/{segment(name)}")

    def upload_artifact(
        self,
        model_name: str,
        path: Union[str, Path],
        filename: Optional[str] = None,
    ) -> dict:
        """Upload a model file. Returns artifact_uri and artifact_sha256."""
        source = Path(path)
        name = filename or source.name
        url = f"/models/{segment(model_name)}/artifacts/{segment(name)}"
        with source.open("rb") as handle:
            return self._request(
                "PUT",
                url,
                content=iter(lambda: handle.read(1024 * 1024), b""),
                timeout=max(self._timeout, 600),
            )

    def create_version(
        self,
        model_name: str,
        version: str,
        artifact_uri: str,
        framework: Optional[str] = None,
        python_version: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[Dict[str, Any]] = None,
        metrics: Optional[Dict[str, float]] = None,
        params: Optional[Dict[str, Any]] = None,
        artifact_sha256: Optional[str] = None,
        feature_names: Optional[List[str]] = None,
    ) -> dict:
        body = {
            "version": version,
            "artifact_uri": artifact_uri,
            "artifact_sha256": artifact_sha256,
            "feature_names": feature_names,
            "framework": framework,
            "python_version": python_version,
            "description": description,
            "tags": tags or {},
            "metrics": metrics or {},
            "params": params or {},
        }
        path = f"/models/{segment(model_name)}/versions"
        return self._request("POST", path, json=body)

    def list_versions(self, model_name: str, stage: Optional[str] = None) -> List[dict]:
        params = {"stage": stage} if stage else {}
        path = f"/models/{segment(model_name)}/versions"
        return self._request("GET", path, params=params)

    def _version_path(self, model_name: str, version: str) -> str:
        return f"/models/{segment(model_name)}/versions/{segment(version)}"

    def get_version(self, model_name: str, version: str) -> dict:
        return self._request("GET", self._version_path(model_name, version))

    def promote(self, model_name: str, version: str) -> dict:
        """Promote a version to production, archiving the previous one."""
        path = f"{self._version_path(model_name, version)}/promote"
        return self._request("POST", path)

    def get_production(self, model_name: str) -> dict:
        return self._request("GET", f"/models/{segment(model_name)}/production")

    def update_version(
        self,
        model_name: str,
        version: str,
        stage: Optional[str] = None,
        description: Optional[str] = None,
        metrics: Optional[Dict] = None,
    ) -> dict:
        changes = {"stage": stage, "description": description, "metrics": metrics}
        body = {key: value for key, value in changes.items() if value is not None}
        path = self._version_path(model_name, version)
        return self._request("PATCH", path, json=body)

    def log_metric(
        self,
        model_name: str,
        version: str,
        metric_name: str,
        metric_value: float,
        step: int = 0,
    ) -> dict:
        body = {
            "metric_name": metric_name,
            "metric_value": metric_value,
            "step": step,
        }
        path = f"{self._version_path(model_name, version)}/metrics"
        return self._request("POST", path, json=body)

    def get_metric_history(
        self, model_name: str, version: str, metric_name: Optional[str] = None
    ) -> List[dict]:
        params = {"metric_name": metric_name} if metric_name else {}
        path = f"{self._version_path(model_name, version)}/metrics"
        return self._request("GET", path, params=params)

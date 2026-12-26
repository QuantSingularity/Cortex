"""Clients for serving, drift detection and the scheduler."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ._http import BaseClient, segment


class ServingClient(BaseClient):
    def predict(
        self,
        model_name: str,
        features: List[Dict[str, Any]],
        return_proba: bool = False,
    ) -> dict:
        """Run inference. Rows are matched to the model by feature name."""
        body = {"features": features, "return_proba": return_proba}
        return self._request("POST", f"/predict/{segment(model_name)}", json=body)

    async def apredict(
        self,
        model_name: str,
        features: List[Dict[str, Any]],
        return_proba: bool = False,
    ) -> dict:
        body = {"features": features, "return_proba": return_proba}
        path = f"/predict/{segment(model_name)}"
        return await self._arequest("POST", path, json=body)

    def deploy(
        self, model_name: str, version: str, config: Optional[Dict] = None
    ) -> dict:
        body = {"model_name": model_name, "version": version, "config": config or {}}
        return self._request("POST", "/deployments/", json=body)

    def undeploy(self, model_name: str) -> None:
        self._request("DELETE", f"/deployments/{segment(model_name)}")

    def list_deployments(self, active_only: bool = True) -> List[dict]:
        params = {"active_only": active_only}
        return self._request("GET", "/deployments/", params=params)

    def list_loaded(self) -> List[dict]:
        return self._request("GET", "/predict/loaded")


class DriftClient(BaseClient):
    def upload_reference(
        self,
        model_name: str,
        version: str,
        feature_name: str,
        samples: List[float],
    ) -> dict:
        """Store the training time distribution of one feature."""
        body = {
            "model_name": model_name,
            "version": version,
            "feature_name": feature_name,
            "samples": samples,
        }
        return self._request("POST", "/reference/", json=body)

    def check(
        self,
        model_name: str,
        version: str,
        feature_name: str,
        current_samples: List[float],
        ks_threshold: Optional[float] = None,
        psi_threshold: Optional[float] = None,
    ) -> List[dict]:
        """Run KS and PSI. Thresholds left as None use the server defaults."""
        body: Dict[str, Any] = {
            "model_name": model_name,
            "version": version,
            "feature_name": feature_name,
            "current_samples": current_samples,
        }
        if ks_threshold is not None:
            body["ks_threshold"] = ks_threshold
        if psi_threshold is not None:
            body["psi_threshold"] = psi_threshold
        return self._request("POST", "/drift/check", json=body)

    def list_reports(
        self,
        model_name: Optional[str] = None,
        feature_name: Optional[str] = None,
        drift_only: bool = False,
        limit: int = 100,
    ) -> List[dict]:
        params: Dict[str, Any] = {"limit": limit, "drift_only": drift_only}
        if model_name:
            params["model_name"] = model_name
        if feature_name:
            params["feature_name"] = feature_name
        return self._request("GET", "/drift/reports", params=params)

    def summary(self, model_name: str) -> List[dict]:
        params = {"model_name": model_name}
        return self._request("GET", "/drift/reports/summary", params=params)


class SchedulerClient(BaseClient):
    def trigger(
        self,
        model_name: str,
        trigger_type: str = "manual",
        metadata: Optional[Dict] = None,
    ) -> dict:
        body = {
            "model_name": model_name,
            "trigger_type": trigger_type,
            "metadata": metadata or {},
        }
        return self._request("POST", "/jobs/trigger", json=body)

    def schedule(self, model_name: str, cron_expr: str) -> dict:
        """Register a UTC cron schedule, for example '0 2 * * *'."""
        body = {"model_name": model_name, "cron_expr": cron_expr}
        return self._request("POST", "/jobs/schedule", json=body)

    def unschedule(self, model_name: str) -> None:
        self._request("DELETE", f"/jobs/schedules/{segment(model_name)}")

    def list_schedules(self) -> List[dict]:
        return self._request("GET", "/jobs/schedules")

    def list_jobs(
        self,
        model_name: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[dict]:
        params: Dict[str, Any] = {"limit": limit}
        if model_name:
            params["model_name"] = model_name
        if status:
            params["status"] = status
        return self._request("GET", "/jobs/", params=params)

    def get_job(self, job_id: int) -> dict:
        return self._request("GET", f"/jobs/{int(job_id)}")

"""Load a model artifact and run inference with features matched by name.

There is deliberately no fallback: a model that cannot be loaded is an error.
The mock framework exists for wiring tests and must be enabled explicitly.
"""

import io
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from cortex_common.artifacts import ArtifactError, read_artifact


class ModelLoadError(Exception):
    pass


class InvalidInput(ValueError):
    pass


class ProbaUnsupported(ValueError):
    pass


def mock_allowed() -> bool:
    return os.getenv("ALLOW_MOCK_MODELS", "false").lower() == "true"


@dataclass
class LoadedModel:
    framework: str
    model: Any
    feature_names: Optional[List[str]]

    @property
    def is_mock(self) -> bool:
        return self.framework == "mock"

    def matrix(self, rows: List[Dict[str, Any]]) -> List[List[Any]]:
        """Order every row by the model's feature names, never by JSON order."""
        names = self.feature_names
        if names is None:
            return [list(row.values()) for row in rows]
        matrix = []
        for index, row in enumerate(rows):
            missing = [name for name in names if name not in row]
            extra = sorted(set(row) - set(names))
            if missing or extra:
                raise InvalidInput(
                    f"Row {index}: missing {missing}, unexpected {extra}"
                )
            values = [row[name] for name in names]
            if not all(isinstance(v, (bool, int, float, str)) for v in values):
                raise InvalidInput(f"Row {index}: feature values must be scalars")
            matrix.append(values)
        return matrix

    def predict(self, rows: List[Dict[str, Any]], return_proba: bool) -> list:
        matrix = self.matrix(rows)
        if self.framework == "mock":
            return [[0.5, 0.5] if return_proba else 0.5 for _ in matrix]
        if self.framework == "xgboost":
            return self._predict_xgboost(matrix, return_proba)
        return self._predict_sklearn(matrix, return_proba)

    def _predict_sklearn(self, matrix: list, return_proba: bool) -> list:
        if return_proba and not hasattr(self.model, "predict_proba"):
            raise ProbaUnsupported("This model does not provide probabilities")
        if hasattr(self.model, "feature_names_in_"):
            data = pd.DataFrame(matrix, columns=self.feature_names)
        else:
            textual = any(isinstance(v, str) for row in matrix for v in row)
            data = np.array(matrix, dtype=object if textual else float)
        method = self.model.predict_proba if return_proba else self.model.predict
        return np.asarray(method(data)).tolist()

    def _predict_xgboost(self, matrix: list, return_proba: bool) -> list:
        import xgboost

        config = json.loads(self.model.save_config())
        objective = config["learner"]["objective"]["name"]
        if return_proba and objective not in ("binary:logistic", "multi:softprob"):
            raise ProbaUnsupported(f"Objective {objective} has no probabilities")
        data = xgboost.DMatrix(
            np.array(matrix, dtype=float), feature_names=self.model.feature_names
        )
        output = self.model.predict(data)
        if return_proba and objective == "binary:logistic":
            return [[1.0 - float(p), float(p)] for p in output]
        return output.tolist()


def _resolve_names(
    intrinsic: Optional[List[str]], declared: Optional[List[str]], count: int
) -> List[str]:
    """The model's own names win. Declared names fill in when it has none."""
    if intrinsic:
        if declared and set(declared) != set(intrinsic):
            raise ModelLoadError(
                f"Registered feature_names {declared} differ from the model's "
                f"{intrinsic}"
            )
        return intrinsic
    if not declared:
        raise ModelLoadError(
            "The model has no feature names. Register the version with feature_names."
        )
    if len(declared) != count:
        raise ModelLoadError(
            f"Model expects {count} features but {len(declared)} names were registered"
        )
    return declared


def load_model(
    framework: str,
    artifact_uri: str,
    sha256: Optional[str],
    feature_names: Optional[List[str]],
) -> LoadedModel:
    if framework == "mock":
        if not mock_allowed():
            raise ModelLoadError(
                "Mock models are disabled. Set ALLOW_MOCK_MODELS=true for testing."
            )
        return LoadedModel("mock", None, feature_names)
    if framework not in ("sklearn", "xgboost"):
        raise ModelLoadError(f"Unsupported framework '{framework}'")

    try:
        data, digest = read_artifact(artifact_uri)
    except ArtifactError as exc:
        raise ModelLoadError(str(exc)) from exc
    # Verified on the exact bytes that are deserialised below.
    if not sha256 or digest != sha256:
        raise ModelLoadError("Artifact checksum is missing or does not match")

    try:
        if framework == "sklearn":
            import joblib

            model = joblib.load(io.BytesIO(data))
            intrinsic = getattr(model, "feature_names_in_", None)
            intrinsic = None if intrinsic is None else [str(n) for n in intrinsic]
            count = getattr(model, "n_features_in_", len(feature_names or []))
        else:
            import xgboost

            model = xgboost.Booster()
            model.load_model(bytearray(data))
            intrinsic = model.feature_names
            count = model.num_features()
    except Exception as exc:
        raise ModelLoadError(f"Could not deserialise the model: {exc}") from exc

    return LoadedModel(
        framework, model, _resolve_names(intrinsic, feature_names, count)
    )

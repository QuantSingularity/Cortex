import hashlib

import joblib
import numpy as np
import pandas as pd
import pytest
import xgboost
from sklearn.linear_model import LogisticRegression
from src.loader import InvalidInput, ModelLoadError, load_model


@pytest.fixture(autouse=True)
def artifact_root(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.delenv("ALLOW_MOCK_MODELS", raising=False)
    return tmp_path


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _data():
    frame = pd.DataFrame(
        {"a": np.arange(40, dtype=float), "b": np.arange(40, 0, -1, dtype=float)}
    )
    return frame, (frame["a"] > frame["b"]).astype(int)


@pytest.fixture
def sklearn_file(artifact_root):
    frame, label = _data()
    path = artifact_root / "model.joblib"
    joblib.dump(LogisticRegression().fit(frame, label), path)
    return path


def test_rows_are_matched_by_name_not_json_order(sklearn_file):
    model = load_model("sklearn", "model.joblib", _digest(sklearn_file), None)
    assert model.feature_names == ["a", "b"]
    ordered = model.predict([{"a": 39, "b": 1}], return_proba=True)
    reversed_keys = model.predict([{"b": 1, "a": 39}], return_proba=True)
    assert ordered == reversed_keys and ordered[0][1] > 0.9


@pytest.mark.parametrize("row", [{"a": 1}, {"a": 1, "b": 2, "c": 3}, {"a": 1, "b": []}])
def test_wrong_columns_are_rejected(sklearn_file, row):
    model = load_model("sklearn", "model.joblib", _digest(sklearn_file), None)
    with pytest.raises(InvalidInput):
        model.predict([row], return_proba=False)


@pytest.mark.parametrize("digest", [None, "0" * 64])
def test_checksum_is_required(sklearn_file, digest):
    with pytest.raises(ModelLoadError, match="checksum"):
        load_model("sklearn", "model.joblib", digest, None)


def test_registered_names_must_agree_with_the_model(sklearn_file):
    with pytest.raises(ModelLoadError, match="differ"):
        load_model("sklearn", "model.joblib", _digest(sklearn_file), ["x", "y"])


def test_xgboost_model(artifact_root):
    frame, label = _data()
    booster = xgboost.train(
        {"objective": "binary:logistic"}, xgboost.DMatrix(frame, label=label), 10
    )
    path = artifact_root / "model.json"
    booster.save_model(path)
    model = load_model("xgboost", path.as_uri(), _digest(path), None)
    result = model.predict([{"b": 1, "a": 39}, {"b": 39, "a": 1}], return_proba=True)
    assert result[0][1] > 0.5 > result[1][1]


@pytest.mark.parametrize(
    "framework,uri",
    [
        ("xgboost", "s3://models/real.json"),
        ("sklearn", "missing.joblib"),
        ("tensorflow", "model"),
        (None, "model"),
        ("mock", "mock://x"),
    ],
)
def test_there_is_no_mock_fallback(framework, uri):
    with pytest.raises(ModelLoadError):
        load_model(framework, uri, None, None)


def test_mock_must_be_enabled(monkeypatch):
    monkeypatch.setenv("ALLOW_MOCK_MODELS", "true")
    assert load_model("mock", "mock://x", None, None).is_mock

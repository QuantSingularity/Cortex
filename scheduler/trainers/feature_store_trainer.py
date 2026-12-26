"""Train from labelled events and point-in-time features in the feature store.

Set these for the scheduler, then use it as TRAINER_COMMAND:

    TRAINING_LABELS_CSV      CSV with columns entity_id,timestamp,label
    TRAINING_FEATURE_GROUP   Feature group to read
    FEATURE_STORE_URL        Defaults to http://feature-store:8001

The label file must be readable inside the scheduler container.
"""

import csv
import json
import os
from pathlib import Path

import httpx
import joblib
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

BATCH = 5000


def fetch(rows: list) -> list:
    url = os.getenv("FEATURE_STORE_URL", "http://feature-store:8001")
    group = os.environ["TRAINING_FEATURE_GROUP"]
    headers = {"X-API-Key": os.getenv("CORTEX_API_KEY", "")}
    result = []
    with httpx.Client(timeout=120, headers=headers) as client:
        for start in range(0, len(rows), BATCH):
            response = client.post(
                f"{url}/features/{group}/training-data",
                json={"rows": rows[start : start + BATCH]},
            )
            response.raise_for_status()
            result.extend(response.json())
    return result


def main() -> None:
    with open(os.environ["TRAINING_LABELS_CSV"], newline="") as handle:
        labelled = list(csv.DictReader(handle))
    labelled.sort(key=lambda row: row["timestamp"])
    rows = [{k: row[k] for k in ("entity_id", "timestamp")} for row in labelled]

    frame = pd.DataFrame([item["features"] for item in fetch(rows)])
    frame["__label__"] = [int(row["label"]) for row in labelled]
    frame = frame.dropna()

    # Hold out the most recent quarter, which is how the model will be used.
    cut = int(len(frame) * 0.75)
    train, test = frame.iloc[:cut], frame.iloc[cut:]
    if train["__label__"].nunique() < 2 or test["__label__"].nunique() < 2:
        raise SystemExit("Both classes are needed in the training and test periods")

    columns = [name for name in frame.columns if name != "__label__"]
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    model.fit(train[columns].astype(float), train["__label__"])
    scores = model.predict_proba(test[columns].astype(float))[:, 1]

    output = Path(os.environ["CORTEX_OUTPUT_DIR"])
    joblib.dump(model, output / "model.joblib")
    (output / "result.json").write_text(
        json.dumps(
            {
                "artifact_file": "model.joblib",
                "framework": "sklearn",
                "metrics": {
                    "auc": round(float(roc_auc_score(test["__label__"], scores)), 4)
                },
                "params": {"rows": len(frame)},
            }
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()

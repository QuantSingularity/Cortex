"""Example trainer that fits a small classifier on synthetic data.

It demonstrates the TRAINER_COMMAND contract. Replace the data loading and
model with your own before relying on the result.
"""

import json
import os
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def main() -> None:
    rng = np.random.default_rng(42)
    size = 4000
    data = pd.DataFrame(
        {
            "amount": rng.gamma(2.0, 150.0, size),
            "age": rng.integers(18, 80, size),
            "hour": rng.integers(0, 24, size),
        }
    )
    score = 0.006 * data["amount"] + 0.08 * data["hour"] - 0.03 * data["age"] - 2.0
    label = (rng.random(size) < 1 / (1 + np.exp(-score))).astype(int)

    train_x, test_x, train_y, test_y = train_test_split(
        data, label, test_size=0.25, random_state=42
    )
    model = make_pipeline(StandardScaler(), LogisticRegression()).fit(train_x, train_y)
    auc = roc_auc_score(test_y, model.predict_proba(test_x)[:, 1])

    output = Path(os.environ["CORTEX_OUTPUT_DIR"])
    joblib.dump(model, output / "model.joblib")
    (output / "result.json").write_text(
        json.dumps(
            {
                "artifact_file": "model.joblib",
                "framework": "sklearn",
                "metrics": {"auc": round(float(auc), 4)},
                "params": {"data": "synthetic"},
            }
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()

from prometheus_client import Counter, Gauge

DRIFT_SCORE_GAUGE = Gauge(
    "cortex_drift_score",
    "Latest drift score per feature",
    ["model_name", "feature_name", "test_type"],
)
DRIFT_ALERTS_TOTAL = Counter(
    "cortex_drift_alerts_total", "Drift alerts raised", ["model_name", "feature_name"]
)

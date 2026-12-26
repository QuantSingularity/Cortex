from prometheus_client import Counter, Gauge, Histogram

PREDICTIONS_TOTAL = Counter(
    "cortex_predictions_total",
    "Total prediction requests",
    ["model_name", "version", "status"],
)
INFERENCE_LATENCY = Histogram(
    "cortex_inference_duration_seconds",
    "Inference latency in seconds",
    ["model_name", "version"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5],
)
ACTIVE_MODELS = Gauge(
    "cortex_active_deployed_models", "Number of currently deployed models"
)

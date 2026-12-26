from prometheus_client import Counter, Gauge

RETRAINING_JOBS_TOTAL = Counter(
    "cortex_retraining_jobs_total", "Retraining jobs by final status", ["status"]
)
JOBS_RUNNING = Gauge("cortex_retraining_jobs_running", "Retraining jobs running now")

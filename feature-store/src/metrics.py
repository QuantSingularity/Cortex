from prometheus_client import Counter, Histogram

FEATURE_WRITES = Counter(
    "cortex_feature_writes_total", "Feature values written", ["feature_group"]
)
FEATURE_READS = Counter(
    "cortex_feature_reads_total", "Online entity reads", ["feature_group"]
)
WRITE_LATENCY = Histogram(
    "cortex_feature_write_duration_seconds", "Feature write latency"
)

# Cortex

**The shared MLOps backbone for features, models, inference, drift detection and retraining.**

Cortex is the AI/ML backbone that downstream services use for feature management,
model versioning, real-time inference, drift detection and retraining. It runs as
five FastAPI services behind one Python SDK, started together with Docker
Compose.

| Capability      | Details                                                                   |
| --------------- | ------------------------------------------------------------------------- |
| Feature store   | Typed features, online (Redis) and offline (PostgreSQL), point-in-time    |
| Model registry  | Versions, stages, metrics and artifact storage with SHA-256 checksums     |
| Serving         | Inference for scikit-learn and XGBoost models, matched by feature name    |
| Drift detection | KS test and PSI, on request or from the Kafka stream                      |
| Retraining      | Manual, cron and drift triggered jobs that register `staging` versions    |
| SDK             | `cortex-sdk` for Python 3.9 or newer, with a Kafka publisher              |
| Operations      | API key roles, dead-letter topic, Prometheus metrics and a Grafana screen |

## Contents

- [Architecture](#architecture)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Security](#security)
- [Serving Your Own Models](#serving-your-own-models)
- [Training Data](#training-data)
- [Retraining](#retraining)
- [Kafka](#kafka)
- [API Reference](#api-reference)
- [Prometheus Metrics](#prometheus-metrics)
- [Scaling](#scaling)
- [Using Cortex From Another Service](#using-cortex-from-another-service)
- [Upgrading From 0.1](#upgrading-from-01)
- [Development](#development)
- [CI/CD](#cicd)
- [License](#license)

---

## Architecture

Applications call every service over HTTP with an `X-API-Key` header, and publish
feature events to Kafka.

```mermaid
flowchart LR
    apps(["Applications<br/>cortex-sdk"])
    kafka[["Kafka<br/>cortex.features"]]
    fs["Feature Store<br/>:8001"]
    drift["Drift Detection<br/>:8004"]
    sched["Scheduler<br/>:8005"]
    serving["Serving<br/>:8003"]
    reg["Model Registry<br/>:8002"]

    apps -->|feature events| kafka
    kafka --> fs
    kafka --> drift
    drift -->|drift detected| sched
    sched -->|new staging version| reg
    apps --> serving
    serving -->|reads version| reg
    apps --> fs & drift & sched & reg

    classDef edge fill:#1f6feb,stroke:#58a6ff,color:#fff
    class apps,kafka edge
```

### Data stores

```mermaid
flowchart TB
    all["All five services"] --> pg[("PostgreSQL<br/>history, registry,<br/>reports, jobs")]
    online["Feature Store<br/>Drift Detection"] --> redis[("Redis<br/>online values,<br/>drift windows")]
    writers["Model Registry<br/>Scheduler"] -->|write| art[("Artifacts<br/>volume or S3")]
    serving["Serving"] -->|reads| art
```

Prometheus scrapes every service on `/metrics`, and Grafana reads from
Prometheus.

### Components

| Service           | Port | Description                                             |
| ----------------- | ---- | ------------------------------------------------------- |
| `feature-store`   | 8001 | Typed features, online (Redis) and offline (PostgreSQL) |
| `model-registry`  | 8002 | Versions, stages, metrics and artifact storage          |
| `serving`         | 8003 | Inference for scikit-learn and XGBoost models           |
| `drift-detection` | 8004 | KS test and PSI, on request or from the Kafka stream    |
| `scheduler`       | 8005 | Manual, cron and drift triggered retraining             |
| `prometheus`      | 9090 | Metrics collection                                      |
| `grafana`         | 3000 | Dashboards (user `admin`, password in `.env`)           |
| `kafka`           | 9092 | Feature event streaming                                 |
| `postgres`        | 5432 | Offline store, registry, deployments and reports        |
| `redis`           | 6379 | Online feature store                                    |

All published ports bind to `127.0.0.1` unless `BIND_ADDRESS` says otherwise.
The stack also runs `zookeeper` for Kafka and a one-off `migrate` container.

---

## Quick Start

Requirements: Docker 24 or newer with Compose v2, and Python 3.9 or newer for
the SDK.

```bash
git clone https://github.com/QuantSingularity/Cortex.git
cd Cortex
cp .env.example .env
```

To follow the example below, set the bundled trainer in `.env`. It learns from
synthetic data, so replace it before real use.

```
TRAINER_COMMAND=python /app/trainers/example_trainer.py
```

Start the stack. `start.sh` generates any missing secrets in `.env`, and a
one-off `migrate` container prepares the database.

```bash
./start.sh
pip install ./sdk
export CORTEX_API_KEY="$(grep '^CORTEX_API_KEY=' .env | cut -d= -f2)"
```

| Service         | URL                        |
| --------------- | -------------------------- |
| Feature Store   | http://localhost:8001/docs |
| Model Registry  | http://localhost:8002/docs |
| Serving         | http://localhost:8003/docs |
| Drift Detection | http://localhost:8004/docs |
| Scheduler       | http://localhost:8005/docs |
| Prometheus      | http://localhost:9090      |
| Grafana         | http://localhost:3000      |

| Command                                      | Action                    |
| -------------------------------------------- | ------------------------- |
| `./start.sh`                                 | Build and start the stack |
| `./start.sh --logs`                          | Follow the logs           |
| `./start.sh --down`                          | Stop the stack            |
| `./start.sh --down-v`                        | Stop and wipe all volumes |
| `docker compose up --build -d feature-store` | Rebuild one service       |
| `docker compose logs -f serving`             | Follow one service's logs |

### End-to-end example

```python
import random
import time

from cortex_sdk import CortexClient, CortexConfig

client = CortexClient(config=CortexConfig.from_env())
print(client.health_check())

# Feature store: features are declared with a type, and writes are validated
client.features.create_group("user_features", description="User level features")
client.features.add_feature_definition("user_features", "amount", dtype="float")
client.features.add_feature_definition("user_features", "age", dtype="int")
client.features.add_feature_definition("user_features", "hour", dtype="int")

row = {"amount": 250.0, "age": 34, "hour": 14}
client.features.push("user_features", "u_001", row)
print(client.features.get("user_features", ["u_001"])[0]["features"])

# Train: the scheduler runs the trainer and registers a staging version
client.registry.create_model("fraud_model", description="Fraud detector")
job_id = client.scheduler.trigger("fraud_model")["job_id"]

while (job := client.scheduler.get_job(job_id))["status"] in ("pending", "running"):
    time.sleep(1)
if job["status"] != "success":
    raise SystemExit(job["error_message"])
version = job["metadata"]["new_version"]

# Promote and deploy are explicit steps
client.registry.promote("fraud_model", version)
client.serving.deploy("fraud_model", version)

result = client.serving.predict("fraud_model", [row], return_proba=True)
print(result["predictions"], f"{result['latency_ms']} ms")

# Drift detection
reference = [random.gauss(300, 80) for _ in range(1000)]
client.drift.upload_reference("fraud_model", version, "amount", reference)

current = [random.gauss(700, 120) for _ in range(300)]
for report in client.drift.check("fraud_model", version, "amount", current):
    status = "DRIFT" if report["drift_detected"] else "OK"
    print(f"{report['test_type'].upper():4s} {status}  {report['statistic']:.4f}")

# Retrain every day at 02:00 UTC
client.scheduler.schedule("fraud_model", "0 2 * * *")
```

---

## Configuration

Settings come from `.env`. See `.env.example` for the full list.

### Secrets and access

| Variable                 | Default     | Description                                          |
| ------------------------ | ----------- | ---------------------------------------------------- |
| `CORTEX_API_KEY`         | generated   | Admin key, required                                  |
| `CORTEX_WRITE_KEY`       | generated   | Write key, optional                                  |
| `CORTEX_READ_KEY`        | generated   | Read key, optional                                   |
| `POSTGRES_PASSWORD`      | generated   | Database password                                    |
| `GRAFANA_ADMIN_PASSWORD` | generated   | Grafana `admin` password                             |
| `BIND_ADDRESS`           | `127.0.0.1` | Address the published ports bind to                  |
| `CORS_ALLOW_ORIGINS`     | empty       | Comma separated browser origins. Empty disables CORS |
| `CORTEX_AUTH_DISABLED`   | `false`     | Turns authentication off, for local development only |

"Generated" means `start.sh` creates a random value when the variable is empty.

### Data stores and Kafka

| Variable                     | Default                      | Description                                |
| ---------------------------- | ---------------------------- | ------------------------------------------ |
| `REDIS_URL`                  | `redis://redis:6379/0`       | Online store and drift windows             |
| `ONLINE_TTL_SECONDS`         | `604800`                     | Expiry of an entity's online values        |
| `FEATURE_MAX_FUTURE_SECONDS` | `300`                        | Events stamped further ahead are rejected  |
| `DB_POOL_SIZE`               | `10`                         | Database connections per container         |
| `DB_MAX_OVERFLOW`            | `20`                         | Extra connections allowed under load       |
| `KAFKA_BOOTSTRAP_SERVERS`    | `kafka:29092`                | Broker address inside the stack            |
| `KAFKA_FEATURE_TOPIC`        | `cortex.features`            | Feature event topic                        |
| `KAFKA_DLQ_TOPIC`            | `cortex.features.dlq`        | Dead-letter topic                          |
| `KAFKA_MAX_ATTEMPTS`         | `5`                          | Attempts before a failing message is moved |
| `MODEL_REGISTRY_URL`         | `http://model-registry:8002` | Registry address used by other services    |
| `SCHEDULER_URL`              | `http://scheduler:8005`      | Scheduler address used by drift detection  |

`DATABASE_URL` is assembled by `docker-compose.yml`.

### Artifacts and serving

| Variable             | Default     | Description                                      |
| -------------------- | ----------- | ------------------------------------------------ |
| `ARTIFACT_STORE`     | `local`     | Where new uploads go: `local` or `s3`            |
| `S3_BUCKET`          | unset       | Bucket for S3 storage                            |
| `S3_PREFIX`          | unset       | Key prefix inside the bucket                     |
| `S3_ENDPOINT_URL`    | unset       | Endpoint for S3 compatible storage               |
| `MAX_ARTIFACT_BYTES` | `536870912` | Largest artifact accepted                        |
| `ALLOW_MOCK_MODELS`  | `false`     | Allows `framework="mock"`, for wiring tests only |

S3 credentials come from the usual `AWS_*` variables or an instance role.

### Drift detection and retraining

| Variable                  | Default | Description                                            |
| ------------------------- | ------- | ------------------------------------------------------ |
| `DRIFT_WINDOW_SIZE`       | `500`   | Streamed values per feature before a check runs        |
| `KS_THRESHOLD`            | `0.01`  | KS p-value below this is drift                         |
| `PSI_THRESHOLD`           | `0.20`  | PSI at or above this is drift                          |
| `TRAINER_COMMAND`         | empty   | Command that trains a model. Jobs fail until it is set |
| `TRAINER_TIMEOUT_SECONDS` | `3600`  | Longest a training run may take                        |
| `DRIFT_COOLDOWN_SECONDS`  | `3600`  | Minimum gap between drift triggers for one model       |
| `SCHEDULER_POLL_SECONDS`  | `10`    | How often due schedules are checked                    |
| `SCHEDULE_GRACE_SECONDS`  | `300`   | A run missed by more than this is skipped              |
| `JOB_HEARTBEAT_SECONDS`   | `15`    | How often a running job reports in                     |
| `JOB_STALE_SECONDS`       | `120`   | Silence after which a job is marked `failed`           |
| `TRAINING_LABELS_CSV`     | unset   | Labels file for `feature_store_trainer.py`             |
| `TRAINING_FEATURE_GROUP`  | unset   | Feature group for `feature_store_trainer.py`           |
| `LOG_LEVEL`               | `INFO`  | Log level of every service                             |

---

## Security

Every API route needs an `X-API-Key` header. `/health`, `/ready`, `/metrics` and
the generated API documentation (`/docs`, `/redoc`, `/openapi.json`) are open.
There are three roles, and each includes the ones below it.

| Key                | Role  | Allows                                                                          |
| ------------------ | ----- | ------------------------------------------------------------------------------- |
| `CORTEX_API_KEY`   | admin | Everything, including uploads, deployments, schedules, references and deletes   |
| `CORTEX_WRITE_KEY` | write | Read, plus feature pushes, metric logging, drift checks and retraining triggers |
| `CORTEX_READ_KEY`  | read  | All `GET` routes, online and training data reads, and predictions               |

| Topic          | Behaviour                                                                                                                                                                                  |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Keys           | Only the admin key is required. Keys need 16 characters or more and must differ. `CORTEX_AUTH_DISABLED=true` turns checks off for local work                                               |
| Admin trust    | Give applications the read or write key. **The admin key is full trust:** scikit-learn models are pickle based, so whoever can upload and deploy one can run code in the serving container |
| Artifacts      | Serving only reads the artifact volume or the configured S3 bucket, and verifies the SHA-256 recorded at registration                                                                      |
| Network        | Keys are shared per role, not per user. Put TLS in front of the services before exposing them                                                                                              |
| CORS           | Off unless `CORS_ALLOW_ORIGINS` lists origins                                                                                                                                              |
| Infrastructure | Redis and Kafka run without authentication. Keep them on a private network                                                                                                                 |
| New routes     | A route needs `read` for `GET` and `admin` for everything else unless it declares otherwise, so new routes fail closed                                                                     |

---

## Serving Your Own Models

```python
stored = client.registry.upload_artifact("fraud_model", "model.joblib")
client.registry.create_version(
    "fraud_model",
    "2.0.0",
    stored["artifact_uri"],
    framework="sklearn",
)
client.serving.deploy("fraud_model", "2.0.0")
```

| Topic         | Rule                                                                                                                                                                                              |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Frameworks    | `sklearn` (joblib or pickle) and `xgboost` (JSON or UBJ saved by `Booster.save_model` or an XGBoost estimator)                                                                                    |
| Feature names | Inputs are matched by feature name, so JSON key order never matters. Names come from the model itself. A model fitted without names needs `feature_names=[...]` on the version, in training order |
| Libraries     | Pickled models must be created with library versions compatible with `serving/requirements.txt`                                                                                                   |
| Failures      | A model that cannot be loaded is rejected at deploy time and the previous deployment keeps serving. There is no fallback prediction                                                               |
| Mock models   | `framework="mock"` returns 0.5 for wiring tests, and only when `ALLOW_MOCK_MODELS=true`. Responses carry `is_mock`                                                                                |
| S3            | With `ARTIFACT_STORE=s3`, uploads go to `S3_BUCKET` and are never overwritten. A version can also point at an existing object as `s3://bucket/key`, inside the configured bucket and `S3_PREFIX`  |
| Deployments   | The `model_deployments` table decides what is served, so all workers and replicas agree, and undeploying takes effect immediately                                                                 |

---

## Training Data

The offline store answers point-in-time questions: for each entity and
timestamp, the latest value of every feature at or before that moment, so
training never sees the future.

```python
rows = client.features.get_training_data(
    "user_features",
    [{"entity_id": "u_001", "timestamp": "2026-03-01T12:00:00Z"}],
    max_age_seconds=86400,  # optional: ignore older values
)
```

Set `exclude_late_arrivals=True` to also ignore values written after the row's
timestamp. One request takes up to 10000 rows.

---

## Retraining

`TRAINER_COMMAND` runs inside the scheduler container with `CORTEX_MODEL_NAME`,
`CORTEX_TRIGGER_TYPE` and `CORTEX_OUTPUT_DIR` set. It writes the model file and
a `result.json` into the output directory:

```json
{
  "artifact_file": "model.joblib",
  "framework": "sklearn",
  "metrics": { "auc": 0.91 },
  "params": {},
  "feature_names": null
}
```

The result is stored and registered as a new `staging` version. Promotion and
deployment stay manual. A custom trainer and its dependencies need to be added
to the scheduler image.

| Bundled trainer            | Description                                                                                                                                                                                                                                                                               |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `example_trainer.py`       | Uses synthetic data                                                                                                                                                                                                                                                                       |
| `feature_store_trainer.py` | Joins a labels CSV (`entity_id,timestamp,label`) to point-in-time features, holds out the most recent quarter and fits a logistic regression. A starting point for numeric features. Reads `TRAINING_LABELS_CSV` and `TRAINING_FEATURE_GROUP`. The CSV must be mounted into the scheduler |

| Rule        | Behaviour                                                                                                 |
| ----------- | --------------------------------------------------------------------------------------------------------- |
| Concurrency | One job per model can be active at a time                                                                 |
| Cooldown    | Drift triggers for a model are limited to one per `DRIFT_COOLDOWN_SECONDS`                                |
| Cron        | Expressions use standard numbering (0 and 7 are Sunday) in UTC                                            |
| Replicas    | Schedules live in the database, so any number of scheduler replicas can run and each due run starts once  |
| Missed runs | A run missed by more than `SCHEDULE_GRACE_SECONDS` is skipped                                             |
| Dead jobs   | A running job sends heartbeats. If its replica dies, the job is marked `failed` after `JOB_STALE_SECONDS` |

---

## Kafka

One topic, `cortex.features`, read independently by the feature store and drift
detection. Each message describes one entity:

```json
{
  "feature_group": "user_features",
  "entity_id": "u_001",
  "features": { "amount": 250.0, "hour": 14 },
  "model_name": "fraud_model",
  "version": null,
  "event_timestamp": "2026-01-01T12:00:00+00:00"
}
```

| Field or behaviour | Meaning                                                                                                     |
| ------------------ | ----------------------------------------------------------------------------------------------------------- |
| `model_name`       | Optional. Without it, the event is not checked for drift                                                    |
| `version`          | Optional. Drift detection then uses the production version                                                  |
| Delivery           | At least once. Feature history is keyed by event time, so a redelivered event with a timestamp adds nothing |
| Drift windows      | `DRIFT_WINDOW_SIZE` values per feature, kept in Redis, so they survive restarts and are shared by replicas  |

### Dead-letter topic

Invalid messages go to `cortex.features.dlq` immediately. A message that fails
for another reason is tried `KAFKA_MAX_ATTEMPTS` times first. Outages of
PostgreSQL, Redis or the registry are retried without limit, so an outage does
not fill the dead-letter topic. Headers record the consumer group, reason and
attempts. After fixing the cause:

```bash
pip install aiokafka
python scripts/replay_dlq.py --dry-run   # list
python scripts/replay_dlq.py             # republish once
```

```python
config = CortexConfig(kafka_bootstrap_servers="localhost:9092", api_key="...")
with CortexClient(config=config).kafka_publisher() as publisher:
    publisher.publish_batch(
        "fraud_model",
        "user_features",
        [{"entity_id": f"u_{i}", "features": {"hour": i % 24}} for i in range(1000)],
    )
```

---

## API Reference

Each service serves interactive documentation at `/docs`. The Role column is the
lowest role that may call the route. Every service also has `/health`, `/ready`
and `/metrics`, which need no key.

### Feature Store (`:8001`)

| Method   | Endpoint                          | Role  | Description                   |
| -------- | --------------------------------- | ----- | ----------------------------- |
| `POST`   | `/feature-groups/`                | admin | Create a feature group        |
| `GET`    | `/feature-groups/`                | read  | List groups                   |
| `GET`    | `/feature-groups/{name}`          | read  | Get a group                   |
| `DELETE` | `/feature-groups/{name}`          | admin | Delete a group and its values |
| `POST`   | `/feature-groups/{name}/features` | admin | Declare a typed feature       |
| `GET`    | `/feature-groups/{name}/features` | read  | List feature definitions      |
| `POST`   | `/features/{group}/push`          | write | Write feature values          |
| `GET`    | `/features/{group}/history`       | read  | Offline history               |
| `POST`   | `/online/{group}/get`             | read  | Latest values                 |
| `POST`   | `/features/{group}/training-data` | read  | Point-in-time features        |

Feature types are `float`, `int`, `string` and `bool`. An online read takes up
to 1000 entities.

An `event_timestamp` more than `FEATURE_MAX_FUTURE_SECONDS` ahead of the
server clock is rejected.

### Model Registry (`:8002`)

| Method   | Endpoint                              | Role  | Description           |
| -------- | ------------------------------------- | ----- | --------------------- |
| `POST`   | `/models/`                            | admin | Register a model      |
| `GET`    | `/models/`                            | read  | List models           |
| `GET`    | `/models/{name}`                      | read  | Get a model           |
| `DELETE` | `/models/{name}`                      | admin | Delete an idle model  |
| `PUT`    | `/models/{name}/artifacts/{filename}` | admin | Upload an artifact    |
| `POST`   | `/models/{name}/versions`             | admin | Create a version      |
| `GET`    | `/models/{name}/versions`             | read  | List versions         |
| `GET`    | `/models/{name}/versions/{v}`         | read  | Get a version         |
| `PATCH`  | `/models/{name}/versions/{v}`         | admin | Update a version      |
| `POST`   | `/models/{name}/versions/{v}/promote` | admin | Promote to production |
| `GET`    | `/models/{name}/production`           | read  | Production version    |
| `POST`   | `/models/{name}/versions/{v}/metrics` | write | Log a metric          |
| `GET`    | `/models/{name}/versions/{v}/metrics` | read  | Metric history        |

Deleting a model also removes its versions, metrics, schedule, drift references
and reports, retraining history and the artifact files in its folder. Files that
another model uses are kept, as are prediction logs and past deployments. A
model cannot be deleted while it is deployed or being retrained.

### Serving (`:8003`)

| Method   | Endpoint                | Role  | Description            |
| -------- | ----------------------- | ----- | ---------------------- |
| `POST`   | `/predict/{model_name}` | read  | Run inference          |
| `GET`    | `/predict/loaded`       | read  | Models being served    |
| `POST`   | `/deployments/`         | admin | Deploy a model version |
| `GET`    | `/deployments/`         | read  | List deployments       |
| `DELETE` | `/deployments/{model}`  | admin | Undeploy a model       |

One prediction request takes up to 10000 rows. Set `return_proba` to get class
probabilities.

### Drift Detection (`:8004`)

| Method   | Endpoint                              | Role  | Description              |
| -------- | ------------------------------------- | ----- | ------------------------ |
| `POST`   | `/reference/`                         | admin | Create or replace        |
| `GET`    | `/reference/`                         | read  | List references          |
| `DELETE` | `/reference/{model}/{version}/{name}` | admin | Delete a reference       |
| `POST`   | `/drift/check`                        | write | Run KS and PSI           |
| `GET`    | `/drift/reports`                      | read  | List reports             |
| `GET`    | `/drift/reports/summary`              | read  | Latest result by feature |

A reference or a check needs at least 10 samples and takes up to 100000.

### Scheduler (`:8005`)

| Method   | Endpoint                  | Role  | Description         |
| -------- | ------------------------- | ----- | ------------------- |
| `POST`   | `/jobs/trigger`           | write | Trigger retraining  |
| `POST`   | `/jobs/schedule`          | admin | Set a cron schedule |
| `GET`    | `/jobs/schedules`         | read  | List schedules      |
| `DELETE` | `/jobs/schedules/{model}` | admin | Remove a schedule   |
| `GET`    | `/jobs/`                  | read  | List jobs           |
| `GET`    | `/jobs/{id}`              | read  | Job details         |

### Query parameters

| Endpoint                                  | Parameters                                                            |
| ----------------------------------------- | --------------------------------------------------------------------- |
| `GET /features/{group}/history`           | `entity_id` (required), `feature_name`, `limit` (100, up to 1000)     |
| `GET /models/{name}/versions`             | `stage`                                                               |
| `GET /models/{name}/versions/{v}/metrics` | `metric_name`                                                         |
| `GET /deployments/`                       | `active_only` (`true`)                                                |
| `GET /reference/`                         | `model_name`                                                          |
| `GET /drift/reports`                      | `model_name`, `feature_name`, `drift_only`, `limit` (100, up to 1000) |
| `GET /drift/reports/summary`              | `model_name` (required)                                               |
| `GET /jobs/`                              | `model_name`, `status`, `limit` (50, up to 500)                       |

---

## Prometheus Metrics

| Metric                                  | Type      | Labels                                |
| --------------------------------------- | --------- | ------------------------------------- |
| `cortex_predictions_total`              | Counter   | `model_name, version, status`         |
| `cortex_inference_duration_seconds`     | Histogram | `model_name, version`                 |
| `cortex_active_deployed_models`         | Gauge     |                                       |
| `cortex_drift_score`                    | Gauge     | `model_name, feature_name, test_type` |
| `cortex_drift_alerts_total`             | Counter   | `model_name, feature_name`            |
| `cortex_feature_writes_total`           | Counter   | `feature_group`                       |
| `cortex_feature_reads_total`            | Counter   | `feature_group`                       |
| `cortex_feature_write_duration_seconds` | Histogram |                                       |
| `cortex_retraining_jobs_total`          | Counter   | `status`                              |
| `cortex_retraining_jobs_running`        | Gauge     |                                       |
| `cortex_models_in_production`           | Gauge     |                                       |
| `cortex_dead_letters_total`             | Counter   | `group`                               |

Each container runs one worker so these counters stay accurate. Standard HTTP
request metrics are exposed as well. Grafana is provisioned with the
**Cortex MLOps Overview** dashboard.

---

## Scaling

The Cortex services can run several replicas. Give the published port a range,
then scale. Prometheus discovers each replica through DNS.

```bash
export SERVING_PORT=8003-8005
docker compose up -d --scale serving=3
```

The other port variables are `FEATURE_STORE_PORT`, `MODEL_REGISTRY_PORT`,
`DRIFT_DETECTION_PORT` and `SCHEDULER_PORT`.

Kafka consumers share a topic with three partitions, so more than three
replicas of the feature store or drift detection add no stream processing
throughput. A topic created by an earlier release keeps its partition count.
PostgreSQL, Redis and Kafka are single instances in this Compose file.

`scripts/load_test.py` reports throughput and latency for feature writes, online
reads and predictions. Run it on hardware like yours before relying on any
capacity figure.

---

## Using Cortex From Another Service

```python
cortex = CortexClient(config=CortexConfig.from_env())

rows = cortex.features.get("transaction_features", [transaction_id])
result = cortex.serving.predict(
    "fraud_model", [rows[0]["features"]], return_proba=True
)

if result["predictions"][0][1] > 0.8:
    cortex.features.push("fraud_alerts", transaction_id, rows[0]["features"])
```

`CortexConfig.from_env()` reads these variables:

| Variable                         | Default                  | Description                    |
| -------------------------------- | ------------------------ | ------------------------------ |
| `CORTEX_API_KEY`                 | unset                    | Key sent with every request    |
| `CORTEX_BASE_URL`                | `http://localhost`       | Host, combined with each port  |
| `CORTEX_FEATURE_STORE_URL`       | base URL and port `8001` | Feature store address          |
| `CORTEX_MODEL_REGISTRY_URL`      | base URL and port `8002` | Registry address               |
| `CORTEX_SERVING_URL`             | base URL and port `8003` | Serving address                |
| `CORTEX_DRIFT_DETECTION_URL`     | base URL and port `8004` | Drift detection address        |
| `CORTEX_SCHEDULER_URL`           | base URL and port `8005` | Scheduler address              |
| `CORTEX_KAFKA_BOOTSTRAP_SERVERS` | unset                    | Needed for the Kafka publisher |
| `CORTEX_TIMEOUT`                 | `10`                     | Request timeout in seconds     |

Errors are raised as `CortexError` or one of its subclasses: `CortexAuthError`,
`CortexNotFoundError`, `CortexConflictError` and `CortexServiceError`.

---

## Upgrading From 0.1

The `migrate` container upgrades an existing database in place. Back it up
first: where the old data broke a rule (two production versions, two active
deployments, two unfinished jobs) the migration keeps the newest and retires the
rest.

| Change             | What to do or expect                                                                                              |
| ------------------ | ----------------------------------------------------------------------------------------------------------------- |
| Duplicate history  | Rows with the same entity, feature and event time are removed, keeping the last one written                       |
| Secrets            | Run `./start.sh`. It adds them to your existing `.env`. Keep the `POSTGRES_PASSWORD` your volume was created with |
| Authentication     | Clients must send the API key. The SDK reads `CORTEX_API_KEY`                                                     |
| Deployments        | Serving no longer loads production versions automatically. Deploy them                                            |
| Checksums          | A version registered without one cannot be deployed. Upload the file and register it as a new version             |
| Feature validation | Writes to undeclared or wrongly typed features are now rejected                                                   |
| KS significance    | The default level is 0.01 (previously 0.05)                                                                       |
| `cortex.drift`     | The unused topic is gone. Drift detection calls the scheduler over HTTP                                           |

---

## Development

The services and tests need Python 3.11 or newer.

```bash
python -m venv .venv && . .venv/bin/activate
pip install pytest "moto[server]" ./common ./sdk \
  -r feature-store/requirements.txt -r model-registry/requirements.txt \
  -r serving/requirements.txt -r drift-detection/requirements.txt \
  -r scheduler/requirements.txt

# Unit tests. Integration tests are skipped without the variables below.
./scripts/run_tests.sh

# Integration tests. Both stores are wiped, so use throwaway ones.
export TEST_DATABASE_URL=postgresql://user:password@localhost:5432/cortex_test
export TEST_REDIS_URL=redis://localhost:6379/1
export TEST_KAFKA_BOOTSTRAP=localhost:9092   # optional
./scripts/run_tests.sh
```

With the stack running, `python scripts/smoke_test.py` checks it end to end. It
needs `TRAINER_COMMAND` set and `CORTEX_API_KEY` exported.

### Testing

| Suite              | Location                | Needs                             |
| ------------------ | ----------------------- | --------------------------------- |
| Shared package     | `common/tests`          | Nothing external                  |
| Service unit tests | `<service>/tests`       | Nothing external                  |
| SDK                | `sdk/tests`             | Nothing external                  |
| Integration        | `tests/integration`     | PostgreSQL, Redis, optional Kafka |
| Smoke              | `scripts/smoke_test.py` | A running stack                   |

The model registry is covered by the integration tests only.

### Project Structure

| Path                 | Contents                                                   |
| -------------------- | ---------------------------------------------------------- |
| `common/`            | Shared package: auth, database, models, events, migrations |
| `feature-store/`     | Typed feature store API and Kafka ingestion                |
| `model-registry/`    | Models, versions, metrics and artifact upload              |
| `serving/`           | Deployments and inference                                  |
| `drift-detection/`   | KS and PSI, reference data and stream monitor              |
| `scheduler/`         | Retraining jobs, cron schedules and trainers               |
| `sdk/`               | `cortex-sdk` Python client                                 |
| `infra/`             | Prometheus and Grafana configuration                       |
| `scripts/`           | Test runner, checks, smoke, load and dead-letter tools     |
| `tests/integration/` | Tests against running services                             |
| `.github/`           | CI workflow and its description                            |
| `docker-compose.yml` | The whole stack                                            |
| `start.sh`           | Launcher                                                   |

---

## CI/CD

`.github/workflows/cicd.yml` runs on pushes and pull requests to `main` and
`develop`, on version tags, weekly, and on demand. A version tag must match the
SDK version.

| Job                             | What it checks                                                       |
| ------------------------------- | -------------------------------------------------------------------- |
| Code Quality Checks             | `autoflake`, `black`, `prettier` and `actionlint`                    |
| Static Analysis and Secret Scan | Bandit, and `gitleaks` over the whole history                        |
| CodeQL                          | Python code and the workflows themselves                             |
| Dependency Audit                | `pip-audit` on every dependency set                                  |
| Scripts Validation              | `shellcheck`, `start.sh` behaviour and the Python scripts            |
| Infrastructure Validation       | Configuration drift, Compose, `hadolint` and `promtool`              |
| Documentation Validation        | Links, Python examples and the README API tables against real routes |
| Unit Tests                      | One job per component, with only its own dependencies                |
| SDK                             | Builds the wheel and tests it on Python 3.9 to 3.13                  |
| Integration Tests               | All services against real PostgreSQL, Redis and Kafka, with no skips |
| Image                           | Builds each image, checks the non-root user and scans it             |
| Docker Compose Smoke Test       | Runs the stack, smoke and load tests, then restarts it               |
| CI Success                      | Passes only if every job above passed. Require it in branch rules    |

---

## License

MIT License. See [LICENSE](LICENSE).

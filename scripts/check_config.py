"""Fail when configuration files drift from the code. Standard library only.

Every environment variable read by the services, or referenced by
docker-compose.yml, must be described in .env.example, and each service must be
present in Compose and in the Prometheus scrape configuration.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = [
    "feature-store",
    "model-registry",
    "serving",
    "drift-detection",
    "scheduler",
]
SOURCES = ["common/cortex_common", *(f"{s}/src" for s in SERVICES)]
# Set by docker-compose.yml itself, only for local development, or optional with
# a safe default that users are not expected to change.
NOT_IN_EXAMPLE = {
    "DATABASE_URL",
    "ARTIFACT_ROOT",
    "CORTEX_AUTH_DISABLED",
    "JOB_HEARTBEAT_SECONDS",
    "FEATURE_STORE_PORT",
    "MODEL_REGISTRY_PORT",
    "SERVING_PORT",
    "DRIFT_DETECTION_PORT",
    "SCHEDULER_PORT",
}


def used_variables() -> set:
    pattern = re.compile(r"os\.(?:getenv|environ\.get)\(\s*\"([A-Z0-9_]+)\"")
    names = set()
    for source in SOURCES:
        for path in (ROOT / source).rglob("*.py"):
            names.update(pattern.findall(path.read_text(encoding="utf-8")))
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    names.update(re.findall(r"\$\{([A-Z0-9_]+)", compose))
    return names


def main() -> None:
    problems = []
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    described = set(re.findall(r"^#?\s*([A-Z0-9_]+)=", example, re.M))
    for name in sorted(used_variables() - described - NOT_IN_EXAMPLE):
        problems.append(f".env.example does not describe {name}")

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    prometheus = (ROOT / "infra/prometheus/prometheus.yml").read_text(encoding="utf-8")
    for service in SERVICES:
        if f"dockerfile: {service}/Dockerfile" not in compose:
            problems.append(f"docker-compose.yml does not build {service}")
        if f'names: ["{service}"]' not in prometheus:
            problems.append(f"Prometheus does not scrape {service}")

    for dashboard in (ROOT / "infra/grafana").rglob("*.json"):
        try:
            json.loads(dashboard.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append(f"{dashboard.relative_to(ROOT)}: {exc}")

    for problem in problems:
        print(problem)
    print(f"{len(problems)} configuration problem(s)")
    raise SystemExit(1 if problems else 0)


if __name__ == "__main__":
    main()

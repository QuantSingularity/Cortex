"""Fail when the documentation no longer matches the repository.

Checks that relative Markdown links resolve, Python examples compile and the
README API tables list exactly the routes each service exposes. The last check
needs the service dependencies installed.
"""

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {
    "Feature Store": "feature-store",
    "Model Registry": "model-registry",
    "Serving": "serving",
    "Drift Detection": "drift-detection",
    "Scheduler": "scheduler",
}
UNDOCUMENTED = {"/health", "/ready", "/metrics"}
PRINT_ROUTES = (
    "import json; from src.main import app; "
    "print(json.dumps([[m.upper(), p] for p, ops in app.openapi()['paths'].items() "
    "for m in ops]))"
)


def check_links() -> list:
    problems = []
    for document in ROOT.rglob("*.md"):
        if ".git" in document.parts or "node_modules" in document.parts:
            continue
        text = document.read_text(encoding="utf-8")
        for target in re.findall(r"\]\((?!https?:|mailto:|#)([^)#\s]+)", text):
            if not (document.parent / target).exists():
                problems.append(f"{document.relative_to(ROOT)}: broken link {target}")
    return problems


def check_examples() -> list:
    problems = []
    for document in ROOT.rglob("README.md"):
        if "node_modules" in document.parts:
            continue
        text = document.read_text(encoding="utf-8")
        for number, block in enumerate(
            re.findall(r"```python\n(.*?)```", text, re.S), 1
        ):
            try:
                ast.parse(block)
            except SyntaxError as exc:
                name = document.relative_to(ROOT)
                problems.append(f"{name}: Python example {number}: {exc}")
    return problems


def _normalise(method: str, path: str) -> tuple:
    return method, re.sub(r"\{[^}]*\}", "{}", path)


def documented_routes() -> dict:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    routes = {}
    for title, service in SERVICES.items():
        section = re.search(rf"^### {title} \(.*?(?=^##|\Z)", text, re.S | re.M)
        rows = re.findall(
            r"^\|\s*`(\w+)`\s*\|\s*`([^`]+)`", section.group(0) if section else "", re.M
        )
        routes[service] = {_normalise(*row) for row in rows}
    return routes


def served_routes(service: str) -> set:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "common")}
    output = subprocess.run(
        [sys.executable, "-c", PRINT_ROUTES],
        cwd=ROOT / service,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {
        _normalise(method, path)
        for method, path in json.loads(output)
        if path not in UNDOCUMENTED
    }


def check_api_tables() -> list:
    problems = []
    for service, documented in documented_routes().items():
        served = served_routes(service)
        for method, path in sorted(served - documented):
            problems.append(f"README is missing {service}: {method} {path}")
        for method, path in sorted(documented - served):
            problems.append(f"README lists a missing {service} route: {method} {path}")
    return problems


def main() -> None:
    problems = check_links() + check_examples() + check_api_tables()
    for problem in problems:
        print(problem)
    print(f"{len(problems)} documentation problem(s)")
    raise SystemExit(1 if problems else 0)


if __name__ == "__main__":
    main()

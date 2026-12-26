## CI/CD Pipeline

`.github/workflows/cicd.yml` runs on pushes and pull requests to `main` and
`develop`, on version tags, weekly, and on demand.

| Job                        | What it checks                                                       |
| -------------------------- | -------------------------------------------------------------------- |
| Code Quality Checks        | `autoflake`, `black`, `prettier` and `actionlint`                    |
| Secret and Static Analysis | Bandit, and `gitleaks` over the whole history                        |
| CodeQL                     | Python code and the workflows themselves                             |
| Dependency Audit           | `pip-audit` on every dependency set                                  |
| Scripts Validation         | `shellcheck`, `start.sh` behaviour and the Python scripts            |
| Infrastructure Validation  | Configuration drift, Compose, `hadolint` and `promtool`              |
| Documentation Validation   | Links, Python examples and the README API tables against real routes |
| Unit Tests                 | One job per component, with only its own dependencies                |
| SDK                        | Builds the wheel and tests it on Python 3.9 to 3.13                  |
| Integration Tests          | All services against real PostgreSQL, Redis and Kafka, with no skips |
| Image                      | Builds each image, checks the non-root user and scans it             |
| Docker Compose Smoke Test  | Runs the stack, smoke and load tests, then restarts it               |
| CI Success                 | Passes only if every job above passed. Require it in branch rules    |

### Releasing

Set the version in `sdk/pyproject.toml`, then push a matching tag such as
`v0.2.0`. The pipeline checks that the tag matches and runs every job. It does
not publish container images or create a GitHub release. The SDK package built
on Python 3.11 is kept as a workflow artifact.

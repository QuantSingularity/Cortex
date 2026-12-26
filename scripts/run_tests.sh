#!/usr/bin/env bash
# Run every test suite. Each service has its own `src` package, so they run
# separately. Integration tests need TEST_DATABASE_URL and TEST_REDIS_URL.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1

for suite in common feature-store serving drift-detection scheduler sdk; do
  echo "== ${suite}"
  (cd "${root}/${suite}" &&
    PYTHONPATH=".:src:${root}/common" python -m pytest -q -p no:cacheprovider tests)
done

echo "== integration"
(cd "${root}" && python -m pytest -q -p no:cacheprovider tests/integration)

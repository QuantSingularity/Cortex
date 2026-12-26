#!/usr/bin/env bash
#
# Cortex launcher
#
#   ./start.sh            Start the full stack
#   ./start.sh --down     Stop the stack
#   ./start.sh --down-v   Stop and wipe all volumes
#   ./start.sh --logs     Tail logs
#
set -euo pipefail
cd "$(dirname "$0")"

ensure_env() {
  if [ ! -f .env ]; then
    (umask 077 && cp .env.example .env)
    echo "Created .env from .env.example"
  fi
}

# Append a random value for any secret that is missing or empty.
ensure_secret() {
  local key="$1" value
  if grep -qE "^${key}=.+" .env; then
    return
  fi
  value="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  grep -v "^${key}=" .env > .env.tmp || true
  printf '%s=%s\n' "$key" "$value" >> .env.tmp
  cat .env.tmp > .env
  rm -f .env.tmp
  echo "Generated ${key} in .env"
}

prepare() {
  ensure_env
  ensure_secret CORTEX_API_KEY
  ensure_secret CORTEX_WRITE_KEY
  ensure_secret CORTEX_READ_KEY
  ensure_secret POSTGRES_PASSWORD
  ensure_secret GRAFANA_ADMIN_PASSWORD
}

case "${1:-up}" in
  --down) prepare && docker compose down ;;
  --down-v) prepare && docker compose down -v ;;
  --logs) prepare && docker compose logs -f ;;
  up)
    prepare
    docker compose up -d --build
    cat <<'MSG'

Cortex is starting. API docs:
  Feature Store    http://localhost:8001/docs
  Model Registry   http://localhost:8002/docs
  Serving          http://localhost:8003/docs
  Drift Detection  http://localhost:8004/docs
  Scheduler        http://localhost:8005/docs
  Prometheus       http://localhost:9090
  Grafana          http://localhost:3000

Send a key from .env in the X-API-Key header: CORTEX_API_KEY (admin),
CORTEX_WRITE_KEY or CORTEX_READ_KEY.
MSG
    ;;
  *)
    echo "Usage: ./start.sh [--down|--down-v|--logs]" >&2
    exit 2
    ;;
esac

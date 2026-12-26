#!/usr/bin/env bash
# Check that start.sh generates strong, distinct secrets, keeps existing values
# and is safe to run twice. Docker is replaced by a stub.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir "$work/bin"
printf '#!/bin/sh\nexit 0\n' >"$work/bin/docker"
chmod +x "$work/bin/docker"
cp "$root/start.sh" "$root/.env.example" "$work/"
export PATH="$work/bin:$PATH"
cd "$work"

secrets='^(CORTEX_API_KEY|CORTEX_WRITE_KEY|CORTEX_READ_KEY|POSTGRES_PASSWORD|GRAFANA_ADMIN_PASSWORD)=.{32,}'

./start.sh >/dev/null
count="$(grep -E "$secrets" .env | cut -d= -f2 | sort -u | wc -l)"
[ "$count" -eq 5 ] || { echo "expected 5 distinct secrets, found $count"; exit 1; }

cp .env first.env
./start.sh >/dev/null
cmp -s .env first.env || { echo "a second run changed .env"; exit 1; }

# An existing password must survive, even without a trailing newline.
printf 'POSTGRES_PASSWORD=keep-me' >.env
./start.sh >/dev/null
grep -qx 'POSTGRES_PASSWORD=keep-me' .env || { echo "password was replaced"; exit 1; }
grep -qE '^CORTEX_API_KEY=.{32,}' .env || { echo "API key was not added"; exit 1; }

echo "start.sh checks passed"

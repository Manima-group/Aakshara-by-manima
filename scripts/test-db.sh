#!/usr/bin/env bash
# Disposable PostgreSQL 16 for the API test suite (synthetic data only, local use only).
#   scripts/test-db.sh          start (or reuse) the container and print the env to export
#   scripts/test-db.sh stop     remove it
# Usage from the repo root:
#   eval "$(scripts/test-db.sh)" && (cd apps/api && uv run pytest)
set -euo pipefail
NAME=${AAKSHARA_TEST_PG_NAME:-aakshara-test-pg}
PORT=${AAKSHARA_TEST_PG_PORT:-55432}
IMAGE=${AAKSHARA_TEST_PG_IMAGE:-postgres:16-alpine}
PW=postgres  # throwaway container bound to 127.0.0.1 only

if [[ "${1:-}" == "stop" ]]; then
  docker rm -f "$NAME" >/dev/null 2>&1 && echo "removed $NAME" >&2 || echo "$NAME not running" >&2
  exit 0
fi

command -v docker >/dev/null || { echo "docker is required (or point AAKSHARA_TEST_ADMIN_DSN at your own PostgreSQL 16)" >&2; exit 1; }

if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  echo "starting $NAME on 127.0.0.1:$PORT ..." >&2
  docker run -d --name "$NAME" -e POSTGRES_PASSWORD="$PW" -p "127.0.0.1:$PORT:5432" \
    --tmpfs /var/lib/postgresql/data "$IMAGE" >/dev/null
fi

for _ in $(seq 1 60); do
  if docker exec "$NAME" pg_isready -U postgres -h 127.0.0.1 >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$NAME" pg_isready -U postgres -h 127.0.0.1 >/dev/null || { echo "postgres did not become ready" >&2; docker logs "$NAME" >&2; exit 1; }

echo "ready. The test suite creates the aakshara_owner/aakshara_app roles and the aakshara_test database itself." >&2
echo "export AAKSHARA_TEST_ADMIN_DSN=postgresql://postgres:$PW@127.0.0.1:$PORT/postgres"
echo "export AAKSHARA_TEST_DB_HOST=127.0.0.1:$PORT"

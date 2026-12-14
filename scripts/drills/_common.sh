# Shared helpers for operational drills (run from the repository root against the docker compose stack).
set -euo pipefail
COMPOSE=(docker compose ${ENV_FILE:+--env-file "$ENV_FILE"})
API=${API_URL:-http://localhost:8000}
log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
psql_admin() { "${COMPOSE[@]}" exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 -tA "$@"; }
wait_healthy() {
  local svc=$1 i
  for i in $(seq 1 60); do
    [ "$("${COMPOSE[@]}" ps --format '{{.Health}}' "$svc" 2>/dev/null)" = "healthy" ] && return 0
    sleep 2
  done
  log "FAIL: $svc not healthy"; return 1
}
envval() { grep -E "^$1=" "${ENV_FILE:-.env}" 2>/dev/null | tail -1 | cut -d= -f2-; }
OWNER_DB_PASSWORD=${OWNER_DB_PASSWORD:-$(envval OWNER_DB_PASSWORD)}

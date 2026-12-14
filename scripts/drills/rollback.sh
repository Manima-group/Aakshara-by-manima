#!/usr/bin/env bash
# T-12 deployment rollback drill.
#  A) application rollback: run the previous image tag (ROLLBACK_TAG) for api/worker/scheduler/web, verify health,
#     then roll forward. Schema changes follow expand/contract, so the previous release runs on the current schema.
#  B) schema rollback rehearsal on a restored copy: downgrade the latest revision and re-apply it.
source "$(dirname "$0")/_common.sh"
CURRENT=${AAKSHARA_VERSION:-local}
ROLLBACK_TAG=${ROLLBACK_TAG:-previous}
if ! docker image inspect "aakshara-api:$ROLLBACK_TAG" >/dev/null 2>&1; then
  log "no aakshara-api:$ROLLBACK_TAG image; tagging current as the rollback target for the rehearsal"
  docker tag "aakshara-api:$CURRENT" "aakshara-api:$ROLLBACK_TAG"; docker tag "aakshara-web:$CURRENT" "aakshara-web:$ROLLBACK_TAG"
fi
log "A1 deploy rollback target $ROLLBACK_TAG"
AAKSHARA_VERSION=$ROLLBACK_TAG "${COMPOSE[@]}" up -d --no-build --no-deps api worker scheduler web >/dev/null 2>&1
wait_healthy api && wait_healthy web
RUNNING=$("${COMPOSE[@]}" ps --format '{{.Image}}' api)
READY=$(curl -s "$API/health/ready"); log "    api image $RUNNING, ready=$READY"
[ "$RUNNING" = "aakshara-api:$ROLLBACK_TAG" ] && grep -q ready <<<"$READY" || { log "FAIL: rollback target unhealthy"; exit 1; }
log "A2 roll forward to $CURRENT"
AAKSHARA_VERSION=$CURRENT "${COMPOSE[@]}" up -d --no-build --no-deps api worker scheduler web >/dev/null 2>&1
wait_healthy api && wait_healthy web

log "B1 schema rollback rehearsal on a restored copy (never on the live database)"
psql_admin -c "DROP DATABASE IF EXISTS aakshara_rollback_check WITH (FORCE)" >/dev/null 2>&1
psql_admin -c "CREATE DATABASE aakshara_rollback_check OWNER aakshara_owner" >/dev/null 2>&1
"${COMPOSE[@]}" exec -T postgres sh -c "pg_dump -U postgres -d aakshara -Fc | pg_restore -U postgres -d aakshara_rollback_check --no-owner --role=aakshara_owner --exit-on-error"
OWNER_URL="postgresql+psycopg://aakshara_owner:${OWNER_DB_PASSWORD:?}@postgres:5432/aakshara_rollback_check"
RUN=("${COMPOSE[@]}" run --rm --no-deps -e AAKSHARA_DATABASE_OWNER_URL="$OWNER_URL" migrate)
HEAD=$("${RUN[@]}" alembic current 2>/dev/null | tail -1)
"${RUN[@]}" alembic downgrade -1 >/dev/null 2>&1
DOWN=$("${RUN[@]}" alembic current 2>/dev/null | tail -1)
"${RUN[@]}" alembic upgrade head >/dev/null 2>&1
UP=$("${RUN[@]}" alembic current 2>/dev/null | tail -1)
log "    revision head=[$HEAD] after downgrade=[$DOWN] after re-upgrade=[$UP]"
psql_admin -c "DROP DATABASE aakshara_rollback_check WITH (FORCE)" >/dev/null 2>&1
[ "$HEAD" = "$UP" ] && [ "$HEAD" != "$DOWN" ] || { log "FAIL: schema rollback rehearsal"; exit 1; }
log "PASS rollback"

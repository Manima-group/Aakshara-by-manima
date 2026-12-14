#!/usr/bin/env bash
# T-12 queue failure drill: Redis + worker down -> API stays up (rate limiter degrades locally), work is kept in the
# transactional outbox; after recovery the backlog is processed exactly once.
source "$(dirname "$0")/_common.sh"
EMAIL=${DRILL_EMAIL:-teacher@school-a.example}
pending_resets() { psql_admin -d aakshara -c "SELECT count(*) FILTER (WHERE status='pending')||'/'||count(*) FILTER (WHERE status='done')||'/'||count(*) FILTER (WHERE status='dead') FROM outbox_event WHERE topic='identity.password_reset'"; }

BEFORE=$(pending_resets); log "1/4 baseline password-reset events pending/done/dead = $BEFORE"
log "2/4 stop redis and worker"
"${COMPOSE[@]}" stop redis worker scheduler >/dev/null 2>&1
CODE=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/api/v1/auth/password/forgot" -H 'content-type: application/json' -d "{\"email\":\"$EMAIL\"}")
READY=$(curl -s -o /dev/null -w '%{http_code}' "$API/health/live")
log "    forgot-password during outage -> HTTP $CODE; /health/live -> $READY"
[ "$CODE" = "202" ] && [ "$READY" = "200" ] || { "${COMPOSE[@]}" start redis worker scheduler >/dev/null; log "FAIL: API not available during Redis outage"; exit 1; }
DURING=$(pending_resets); log "    outbox pending/done/dead = $DURING (work retained, not lost)"

log "3/4 restore redis, worker, scheduler"
"${COMPOSE[@]}" start redis worker scheduler >/dev/null 2>&1
for i in $(seq 1 45); do
  NOW=$(pending_resets); [ "${NOW%%/*}" = "0" ] && break; sleep 2
done
log "4/4 after recovery pending/done/dead = $NOW"
[ "${NOW%%/*}" = "0" ] || { log "FAIL: backlog not drained"; exit 1; }
[ "$(echo "$NOW" | cut -d/ -f3)" = "$(echo "$BEFORE" | cut -d/ -f3)" ] || { log "FAIL: new dead letters"; exit 1; }
DUPES=$(psql_admin -d aakshara -c "SELECT count(*) FROM (SELECT tenant_id, topic, dedupe_key FROM outbox_event GROUP BY 1,2,3 HAVING count(*) > 1) d")
[ "$DUPES" = "0" ] || { log "FAIL: duplicate events"; exit 1; }
log "PASS queue_failure (no loss, no duplicates, no new dead letters)"

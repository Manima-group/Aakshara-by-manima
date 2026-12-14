#!/usr/bin/env bash
# T-12 backup/restore drill: logical DB backup + private storage archive, restore into a scratch database and
# verify schema, RLS, row counts and tenant isolation. Usage: ENV_FILE=.env scripts/drills/backup_restore.sh
source "$(dirname "$0")/_common.sh"
TS=$(date -u +%Y%m%dT%H%M%SZ)
OUT=${BACKUP_DIR:-./backups}/$TS
mkdir -p "$OUT"

log "1/5 backup: pg_dump (custom format) + role definitions (no passwords) + storage volume"
"${COMPOSE[@]}" exec -T postgres pg_dump -U postgres -d aakshara -Fc > "$OUT/aakshara.dump"
"${COMPOSE[@]}" exec -T postgres pg_dumpall -U postgres --roles-only --no-role-passwords > "$OUT/roles.sql"
"${COMPOSE[@]}" exec -T api tar czf - -C /var/lib/aakshara/storage . > "$OUT/storage.tgz"
(cd "$OUT" && sha256sum aakshara.dump roles.sql storage.tgz > SHA256SUMS)
log "    $(du -h "$OUT/aakshara.dump" | cut -f1) dump, $(du -h "$OUT/storage.tgz" | cut -f1) storage; checksums written"

log "2/5 restore into scratch database aakshara_restore_check"
psql_admin -c "DROP DATABASE IF EXISTS aakshara_restore_check WITH (FORCE)" >/dev/null
psql_admin -c "CREATE DATABASE aakshara_restore_check OWNER aakshara_owner" >/dev/null
"${COMPOSE[@]}" exec -T postgres pg_restore -U postgres -d aakshara_restore_check --no-owner --role=aakshara_owner \
  --exit-on-error < "$OUT/aakshara.dump"
(cd "$OUT" && sha256sum -c SHA256SUMS >/dev/null) && log "    checksums verified"

COUNTS="SELECT string_agg(format('%s=%s', c.relname, (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from public.%I', c.relname), false, true, '')))[1]::text), ',' ORDER BY c.relname)
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'"
SHAPE="SELECT (SELECT count(*) FROM pg_tables WHERE schemaname='public')||'/'||(SELECT count(*) FROM pg_tables WHERE schemaname='public' AND rowsecurity)||'/'||(SELECT count(*) FROM pg_policies WHERE schemaname='public')||'/'||(SELECT version_num FROM alembic_version)"

log "3/5 compare schema shape (tables/RLS-enabled/policies/revision) and per-table row counts"
SRC_SHAPE=$(psql_admin -d aakshara -c "$SHAPE"); DST_SHAPE=$(psql_admin -d aakshara_restore_check -c "$SHAPE")
SRC_COUNTS=$(psql_admin -d aakshara -c "$COUNTS"); DST_COUNTS=$(psql_admin -d aakshara_restore_check -c "$COUNTS")
log "    source  $SRC_SHAPE"; log "    restore $DST_SHAPE"
[ "$SRC_SHAPE" = "$DST_SHAPE" ] || { log "FAIL: schema shape differs"; exit 1; }
[ "$SRC_COUNTS" = "$DST_COUNTS" ] || { log "FAIL: row counts differ"; diff <(tr , '\n' <<<"$SRC_COUNTS") <(tr , '\n' <<<"$DST_COUNTS"); exit 1; }
log "    $(tr , '\n' <<<"$SRC_COUNTS" | wc -l) tables match row-for-row"

log "4/5 RLS still enforced in the restored copy for the runtime role"
ISO=$("${COMPOSE[@]}" exec -T postgres psql -U postgres -d aakshara_restore_check -tA -v ON_ERROR_STOP=1 <<'SQL'
SET ROLE aakshara_app;
SELECT 'nocontext=' || count(*) FROM student;
BEGIN;
SELECT set_config('app.tenant_id', (SELECT id::text FROM tenant WHERE slug='school-a'), true) \g /dev/null
SELECT 'school_a_ctx=' || count(*) || ',foreign=' || count(*) FILTER (WHERE tenant_id <> current_setting('app.tenant_id')::uuid) FROM student;
COMMIT;
SQL
)
log "    $(echo $ISO)"
grep -q "nocontext=0" <<<"$ISO" && grep -q "foreign=0" <<<"$ISO" || { log "FAIL: isolation"; exit 1; }

log "5/5 cleanup scratch database (KEEP_RESTORE=1 to keep)"
[ "${KEEP_RESTORE:-0}" = "1" ] || psql_admin -c "DROP DATABASE aakshara_restore_check WITH (FORCE)" >/dev/null
log "PASS backup_restore ($OUT)"

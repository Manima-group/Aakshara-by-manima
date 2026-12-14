#!/bin/sh
# Postgres container init (runs after 00-roles.sql). Replaces the local-dev role passwords with the values from
# the environment so docker compose never relies on the defaults in 00-roles.sql.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v owner_pw="${OWNER_DB_PASSWORD:?OWNER_DB_PASSWORD is required}" \
  -v app_pw="${APP_DB_PASSWORD:?APP_DB_PASSWORD is required}" <<'SQL'
ALTER ROLE aakshara_owner PASSWORD :'owner_pw';
ALTER ROLE aakshara_app PASSWORD :'app_pw';
SQL

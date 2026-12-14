-- Executed once by the postgres container (docker-entrypoint-initdb.d) or by scripts/dev-db.sh.
-- aakshara_owner: owns schema objects, used only by migrations/seed jobs.
-- aakshara_app: runtime API/worker role. NOT owner, NOSUPERUSER, NOBYPASSRLS (SEC-01).
-- Passwords here are for local Docker development only; staging/production use the secret manager.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aakshara_owner') THEN
    CREATE ROLE aakshara_owner LOGIN PASSWORD 'aakshara_owner' NOSUPERUSER NOCREATEROLE NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aakshara_app') THEN
    CREATE ROLE aakshara_app LOGIN PASSWORD 'aakshara_app' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
  END IF;
END $$;
SELECT 'CREATE DATABASE aakshara OWNER aakshara_owner' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'aakshara')\gexec
\c aakshara
ALTER SCHEMA public OWNER TO aakshara_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS btree_gist;

#!/bin/sh
# Runs when the database is first created, and again from scripts/start.sh, so that an older database
# gets the roles added since. It never changes a role that is there. The app and the metrics exporter
# each get their own role, so neither one works as the superuser.
set -eu
: "${APP_DB_PASSWORD:?}" "${MONITOR_DB_PASSWORD:?}"

# The passwords go in through stdin, so they never show in the process list.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
\\getenv app_password APP_DB_PASSWORD
\\getenv monitor_password MONITOR_DB_PASSWORD
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', name, password)
FROM (VALUES ('harness_app', :'app_password'), ('harness_monitor', :'monitor_password')) AS r (name, password)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \\gexec
-- One per process. Migration 0006 gives them their rights. They can't sign in yet.
SELECT format('CREATE ROLE %I NOLOGIN', name)
FROM (VALUES ('harness_core'), ('harness_api'), ('harness_worker')) AS r (name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \\gexec
GRANT pg_monitor TO harness_monitor;
-- The app applies the migrations itself, so it owns this database and nothing else.
ALTER DATABASE :"DBNAME" OWNER TO harness_app;
SQL

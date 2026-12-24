#!/bin/sh
# Runs when the database is first created, and again from scripts/start.sh, so that an older database
# gets the roles added since. It never changes the password of a role that is there. The app, its
# migrations and the metrics exporter each get their own login, so none of them works as the superuser.
set -eu
: "${APP_DB_PASSWORD:?}" "${MIGRATION_DB_PASSWORD:?}" "${MONITOR_DB_PASSWORD:?}"

# The passwords go in through stdin, so they never show in the process list.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
\\getenv app_password APP_DB_PASSWORD
\\getenv migration_password MIGRATION_DB_PASSWORD
\\getenv monitor_password MONITOR_DB_PASSWORD
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', name, password)
FROM (VALUES ('harness_app', :'app_password'), ('harness_migrate', :'migration_password'),
             ('harness_monitor', :'monitor_password')) AS r (name, password)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \\gexec
-- One per process. Migration 0006 gives them their rights. They can't sign in yet.
SELECT format('CREATE ROLE %I NOLOGIN', name)
FROM (VALUES ('harness_core'), ('harness_api'), ('harness_worker')) AS r (name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \\gexec
GRANT pg_monitor TO harness_monitor;
-- The app's own login has the rights of the three processes and no more. It owns nothing, so it can't
-- turn row security off, lift a trigger or drop a table.
GRANT harness_core, harness_api, harness_worker TO harness_app;
-- Only the migrations own things. An older database belonged to the app until now.
BEGIN;
ALTER DATABASE :"DBNAME" OWNER TO harness_migrate;
REASSIGN OWNED BY harness_app TO harness_migrate;
COMMIT;
SQL

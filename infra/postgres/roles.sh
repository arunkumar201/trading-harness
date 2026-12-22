#!/bin/sh
# Runs once, when the database is first created. The app and the metrics exporter each get their own
# role, so neither one works as the superuser.
set -eu
: "${APP_DB_PASSWORD:?}" "${MONITOR_DB_PASSWORD:?}"

# The passwords go in through stdin, so they never show in the process list.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
\\getenv app_password APP_DB_PASSWORD
\\getenv monitor_password MONITOR_DB_PASSWORD
CREATE ROLE harness_app LOGIN PASSWORD :'app_password';
CREATE ROLE harness_monitor LOGIN PASSWORD :'monitor_password';
GRANT pg_monitor TO harness_monitor;
-- The app applies the migrations itself, so it owns this database and nothing else.
ALTER DATABASE :"DBNAME" OWNER TO harness_app;
SQL

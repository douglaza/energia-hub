#!/bin/sh
set -eu

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', current_database() || '_test', current_user) \gexec
SQL

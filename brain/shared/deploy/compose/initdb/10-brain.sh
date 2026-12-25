#!/bin/sh
# Runs once, on the first start of an empty data volume: the database `state` and the one login the Brain uses, core_app.
# Only core_app may connect to `state`, and nobody but the server's owner to the others.
set -eu
# psql reads the password from its file itself, so the value is in no command line
psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
\set pw `cat /run/brain/core_app.password`
CREATE ROLE core_app LOGIN CONNECTION LIMIT 40 PASSWORD :'pw';
CREATE DATABASE state;
REVOKE CONNECT ON DATABASE state FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE state TO core_app;
ALTER DATABASE state SET synchronous_commit = on;
SQL

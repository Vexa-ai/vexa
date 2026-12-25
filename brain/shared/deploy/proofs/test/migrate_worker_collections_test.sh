#!/usr/bin/env bash
# shared/deploy/proofs/test/migrate_worker_collections_test.sh · migrate's worker collections on a brain whose installing role may not
# act as the application. Runs inside the brain image (the tree at /app, PostgreSQL 16+ under /usr/lib/postgresql), as root, on a
# throwaway server it starts in a folder of its own; it touches no other database.
#   1  a fresh install by a role that is no superuser makes worker:queue, worker:stops and worker:automations
#   2  a second run writes nothing
#   3  once the installing role may no longer SET ROLE core_app, migrate still ends 0, says the collections were not checked and
#      names the grant, and writes nothing
set -euo pipefail
BIN=$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1 || true)
[ -n "$BIN" ] && [ -x "$BIN/initdb" ] || { echo "skip: no PostgreSQL server here"; exit 0; }
[ -x /app/shared/deploy/run/migrate ] || [ -f /app/shared/deploy/run/migrate ] || { echo "skip: no brain tree at /app"; exit 0; }
PATH=$BIN:$PATH
D=$(mktemp -d); chown nobody "$D"; as() { runuser -u nobody -- "$@"; }
trap 'as pg_ctl -D "$D/db" -m immediate stop >/dev/null 2>&1 || true; rm -rf "$D"' EXIT
as initdb -D "$D/db" -U postgres --auth=trust >/dev/null
as pg_ctl -D "$D/db" -o "-k $D -c listen_addresses=" -l "$D/log" -w start >/dev/null
SU="host=$D user=postgres dbname=postgres"
psql "$SU" -X -q -v ON_ERROR_STOP=1 -c "CREATE ROLE installer LOGIN CREATEROLE CREATEDB BYPASSRLS" -c "CREATE DATABASE brain OWNER installer"
DSN="host=$D user=installer dbname=brain"
failed=0
check() { if [ "$2" = 0 ]; then echo "ok   $1"; else echo "FAIL $1${3:+: $3}"; failed=$((failed + 1)); fi; }
count() { psql "host=$D user=postgres dbname=brain" -X -At -c "SELECT (SELECT count(*) FROM node) || ' ' || (SELECT count(*) FROM link)"; }
made() { psql "host=$D user=postgres dbname=brain" -X -At -c "SELECT set_config('core.caller', core_operator()::text, false)" -c "SELECT count(*) FROM node WHERE id IN (core_key_id('worker:queue'), core_key_id('worker:stops'), core_key_id('worker:automations'))" | tail -1; }

out=$(MIGRATE_DSN=$DSN FIRST_OPERATOR_EMAIL=first@example.test bash /app/shared/deploy/run/migrate 2>&1) && rc=0 || rc=$?
check "1 a fresh install by a role that is no superuser ends 0" "$rc" "$out"
[ "$(made)" = 3 ] && r=0 || r=1; check "1 and makes the worker's three collections" $r
before=$(count)
out=$(MIGRATE_DSN=$DSN bash /app/shared/deploy/run/migrate 2>&1) && rc=0 || rc=$?
check "2 a second run ends 0" "$rc" "$out"
[ "$(count)" = "$before" ] && r=0 || r=1; check "2 and writes nothing" $r

psql "$SU" -X -q -v ON_ERROR_STOP=1 -c "GRANT core_app TO installer WITH SET FALSE GRANTED BY installer"
before=$(count)
out=$(MIGRATE_DSN=$DSN bash /app/shared/deploy/run/migrate 2>&1) && rc=0 || rc=$?
check "3 a role that may not SET ROLE core_app: migrate still ends 0" "$rc" "$out"
case "$out" in *"worker collections not checked"*"SET"*core_app*) r=0;; *) r=1;; esac
check "3 and says the collections were not checked, naming the grant" $r "$out"
[ "$(count)" = "$before" ] && r=0 || r=1; check "3 and writes nothing" $r

echo "migrate worker collections: $failed failed"
[ "$failed" = 0 ]

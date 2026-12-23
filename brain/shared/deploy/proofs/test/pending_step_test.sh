#!/bin/bash
# shared/deploy/proofs/test/pending_step_test.sh · the pending schema step (shared/deploy/pending-step.sql, shared/deploy/SCHEMA_PENDING, shared/deploy/run/number-step)
# against a real PostgreSQL, with shared/deploy/run/migrate as it is (only its "cd /app" is pointed at a staged copy of this tree).
# Needs: psql, createdb, dropdb, pg_dump and a superuser connection from the libpq environment (PGHOST, PGPORT, PGUSER); a throwaway
# server, since the core's roles are made in it. No server: prints SKIP and exits 0.
# OLD_TREE=<a checkout whose core/sql hashes to the step's from_sql> adds the proof that a database installed from the old files and
# moved by the step has the same schema as a fresh install from this tree (pg_dump -s, byte for byte).
# Checks: 1 pending: an empty database is refused and not touched   2 pending: a database at the last step is refused, unchanged
#   3 number-step refuses any number but the next   4 number-step numbers it and sqlguard passes   5 the step's from_sql at the step
#   before it: accepted, the new hash recorded   6 another hash at that step: refused   7 the from_sql hash at an earlier step: refused
#   8 the from_sql hash recorded at the new step: refused   9 fresh install from the numbered tree   10 (OLD_TREE) same schema both ways
#   11 (OLD_TREE) the rows step 100 writes into core_write_rule_yes read the same both ways, and no other row is changed
set -uo pipefail
HERE=$(cd "$(dirname "$0")/../../../.." && pwd); T=$(mktemp -d); N=pst$$; ok=0; bad=0
psql -X -Atqc 'select 1' postgres >/dev/null 2>&1 || { echo "pending_step_test: SKIP (no PostgreSQL to connect to)"; exit 0; }
[ -e "$HERE/shared/deploy/SCHEMA_PENDING" ] || { echo "pending_step_test: SKIP (no pending step in this tree)"; exit 0; }
S256=$(command -v sha256sum >/dev/null && echo sha256sum || echo "shasum -a 256")
dbs=""; mkdb() { dropdb --if-exists "$N$1" 2>/dev/null; createdb "$N$1"; dbs="$dbs $N$1"; }
trap 'for d in $dbs; do dropdb --if-exists $d 2>/dev/null; done; rm -rf "$T"' EXIT
say() { if [ "$2" = 1 ]; then ok=$((ok+1)); echo "  ok   $1"; else bad=$((bad+1)); echo "  FAIL $1 ${3:-}"; fi; }
stage() {   # stage <tree> <dir>: the image's layout (shared/deploy/Dockerfile), the deploy folder copied so number-step can change it
  local s=shared/; [ -d "$1/shared/deploy" ] || s=   # a tree from before the folders moved holds them at its top
  local run=run; [ -d "$1/${s}deploy/run" ] || run=bin
  mkdir -p "$2/$s"; cp -R "$1/${s}deploy" "$2/${s}deploy"; ln -s "$1/core" "$2/core"
  if [ $run = run ]; then ln -s "$1/shared/stand" "$2/shared/stand"; ln -s "$1/shared/checks/check" "$2/shared/checks/check"; else ln -s "$1/${s}fixtures" "$2/${s}fixtures"; fi
  (cd "$2" && $S256 core/sql/[0-9]*.sql | $S256 | cut -c1-16 > ${s}deploy/SQL_SHA)
  sed 's#^cd /app$#cd "$APP_DIR"#' "$2/${s}deploy/$run/migrate" > "$2/migrate.sh"; grep -q '^cd "\$APP_DIR"$' "$2/migrate.sh" || { echo "migrate has no cd /app"; exit 1; }; }
mig() { APP_DIR="$1" MIGRATE_DSN="dbname=$N$2" BOOTSTRAP_FIXTURE=1 bash "$1/migrate.sh" 2>&1; }
ver() { psql -X -Atqc "SELECT coalesce((SELECT seq || ' ' || sql_sha FROM brain_deploy.schema_version ORDER BY seq DESC LIMIT 1), 'none')" "$N$1" 2>/dev/null || echo "no bookkeeping"; }
at() {      # at <db> <seq> <sha>: a database holding this tree's core, recorded at (seq, sha)
  mkdb $1; for f in "$HERE"/core/sql/[0-9]*.sql; do psql -X -q -v ON_ERROR_STOP=1 -d "$N$1" < "$f" >/dev/null 2>&1 || { echo "install failed in $f"; exit 1; }; done
  psql -X -q -v ON_ERROR_STOP=1 -d "$N$1" -f "$HERE/shared/deploy/sql/bookkeeping.sql" -c "INSERT INTO brain_deploy.schema_version(seq, sql_sha, build, compat_min) VALUES ($2, '$3', 'test', $2)" >/dev/null 2>&1; }
SEQ=$(cat "$HERE/shared/deploy/SCHEMA_SEQ"); FROM=$(awk -v k=$SEQ '$1==k{print $2}' "$HERE/shared/deploy/SCHEMA_SQL"); NEW=$(cat "$HERE/shared/deploy/SCHEMA_PENDING"); NEXT=$((SEQ+1))
stage "$HERE" "$T/pending"
mkdb a; o=$(mig "$T/pending" a); rc=$?
say "1 pending: an empty database is refused and not touched" $([ $rc != 0 ] && echo "$o" | grep -q "REFUSED: this tree carries a schema step with no number" && [ "$(ver a)" = "no bookkeeping" ] && echo 1 || echo 0) "$o"
at b $SEQ $FROM; o=$(mig "$T/pending" b); rc=$?
say "2 pending: a database at step $SEQ is refused, unchanged" $([ $rc != 0 ] && echo "$o" | grep -q "REFUSED" && [ "$(ver b)" = "$SEQ $FROM" ] && echo 1 || echo 0) "$o"
stage "$HERE" "$T/num"
o=$(SQLGUARD_ROOT="$T/num" bash "$T/num/shared/deploy/run/number-step" $((SEQ+2)) 2>&1); rc=$?
say "3 number-step refuses $((SEQ+2)): only the next number" $([ $rc != 0 ] && [ -e "$T/num/shared/deploy/SCHEMA_PENDING" ] && [ "$(cat "$T/num/shared/deploy/SCHEMA_SEQ")" = "$SEQ" ] && echo 1 || echo 0) "$o"
o=$(SQLGUARD_ROOT="$T/num" bash "$T/num/shared/deploy/run/number-step" $NEXT 2>&1); rc=$?
say "4 number-step $NEXT: the step is shared/deploy/migrations/$NEXT.sql, the ledger ends at $NEXT $NEW, sqlguard passes" $([ $rc = 0 ] && [ -f "$T/num/shared/deploy/migrations/$NEXT.sql" ] && [ ! -e "$T/num/shared/deploy/SCHEMA_PENDING" ] && [ "$(tail -1 "$T/num/shared/deploy/SCHEMA_SQL")" = "$NEXT $NEW" ] && echo "$o" | grep -q "sqlguard: PASS core/sql $NEW = step $NEXT" && echo 1 || echo 0) "$o"
at c $SEQ $FROM; o=$(mig "$T/num" c); rc=$?
say "5 a database at step $SEQ with hash $FROM is moved to step $NEXT, recorded with $NEW" $([ $rc = 0 ] && [ "$(ver c)" = "$NEXT $NEW" ] && echo 1 || echo 0) "$o"
at d $SEQ deadbeefdeadbeef; o=$(mig "$T/num" d); rc=$?
say "6 a database at step $SEQ with another hash is refused, unchanged" $([ $rc != 0 ] && echo "$o" | grep -q "REFUSED: shared/deploy/migrations/$NEXT.sql moves from core/sql $FROM, the database is at deadbeefdeadbeef" && [ "$(ver d)" = "$SEQ deadbeefdeadbeef" ] && echo 1 || echo 0) "$o"
at e $((SEQ-1)) $FROM; o=$(mig "$T/num" e); rc=$?
say "7 hash $FROM recorded at step $((SEQ-1)) is refused, unchanged" $([ $rc != 0 ] && echo "$o" | grep -q "REFUSED: shared/deploy/migrations/$SEQ.sql moves from" && [ "$(ver e)" = "$((SEQ-1)) $FROM" ] && echo 1 || echo 0) "$o"
at f $NEXT $FROM; o=$(mig "$T/num" f); rc=$?
say "8 hash $FROM recorded at step $NEXT is refused, unchanged" $([ $rc != 0 ] && echo "$o" | grep -q "core/sql changed without a new step" && [ "$(ver f)" = "$NEXT $FROM" ] && echo 1 || echo 0) "$o"
mkdb g; o=$(mig "$T/num" g); rc=$?
say "9 a fresh install from the numbered tree is at step $NEXT, $NEW" $([ $rc = 0 ] && [ "$(ver g)" = "$NEXT $NEW" ] && echo 1 || echo 0) "$o"
dump() { pg_dump -s "$N$1" | grep -v '^\\\(un\)\?restrict '; }
if [ -n "${OLD_TREE:-}" ]; then
  stage "$OLD_TREE" "$T/old"; mkdb h; o=$(mig "$T/old" h)
  if [ "$(ver h)" != "$SEQ $FROM" ]; then say "10 OLD_TREE installs at step $SEQ, $FROM" 0 "$(ver h) · $o"; else
    # the rows step 100 writes: the old tree's step into h before the move, this tree's into g; one more row with other words in h
    rows() { psql -X -Atqc "SELECT key || ' | ' || words FROM core_write_rule_yes WHERE key NOT LIKE '%:Other' ORDER BY 1" "$N$1"; }
    psql -X -q -v ON_ERROR_STOP=1 -d "$N"h -f "$(ls "$OLD_TREE"/{shared/,}deploy/migrations/100.sql 2>/dev/null | head -1)" >/dev/null 2>&1; psql -X -q -v ON_ERROR_STOP=1 -d "$N"g -f "$HERE/shared/deploy/migrations/100.sql" >/dev/null 2>&1
    psql -X -q -d "$N"h -c "INSERT INTO core_write_rule_yes (key, words) VALUES ('write.rule:open:add:see:x:Other', 'another row, with words of its own')" >/dev/null 2>&1
    rows h > "$T/rows.before"; at0=$(psql -X -Atqc "SELECT md5(string_agg(key || at::text, ',' ORDER BY key)) FROM core_write_rule_yes" "$N"h)
    dump h > "$T/before.sql"; o=$(mig "$T/num" h); dump h > "$T/moved.sql"; dump g > "$T/fresh.sql"
    rows h > "$T/rows.moved"; rows g > "$T/rows.fresh"; at1=$(psql -X -Atqc "SELECT md5(string_agg(key || at::text, ',' ORDER BY key)) FROM core_write_rule_yes" "$N"h)
    oth=$(psql -X -Atqc "SELECT words FROM core_write_rule_yes WHERE key LIKE '%:Other'" "$N"h)
    say "10 installed from the old files then moved by the step = a fresh install from this tree (pg_dump -s, $(wc -l < "$T/fresh.sql" | tr -d ' ') lines; the step changed $(diff "$T/before.sql" "$T/moved.sql" | grep -c '^>') lines)" $([ "$(ver h)" = "$NEXT $NEW" ] && cmp -s "$T/moved.sql" "$T/fresh.sql" && ! cmp -s "$T/before.sql" "$T/moved.sql" && echo 1 || echo 0) "$o"
    say "11 the rows of core_write_rule_yes: step 100 of the old files then the step = step 100 of this tree ($(wc -l < "$T/rows.fresh" | tr -d ' ') rows, the step changed $(diff "$T/rows.before" "$T/rows.moved" | grep -c '^>')); keys and times kept; a row with other words untouched" $([ -s "$T/rows.fresh" ] && cmp -s "$T/rows.moved" "$T/rows.fresh" && ! cmp -s "$T/rows.before" "$T/rows.moved" && [ "$at0" = "$at1" ] && [ "$oth" = "another row, with words of its own" ] && echo 1 || echo 0) "$(diff "$T/rows.moved" "$T/rows.fresh" | head -3)"
    [ -n "${KEEP_DBS:-}" ] && { echo "  kept: $N""g (fresh) $N""h (moved)"; dbs=$(echo "$dbs" | sed "s/ $N""g//; s/ $N""h//"); }
  fi
else echo "  --   10, 11 not run (OLD_TREE unset): old files then the step = fresh install, schema and the rows of step 100"; fi
echo "pending_step_test: $ok ok, $bad failed"; [ $bad = 0 ]

#!/bin/bash
# shared/deploy/proofs/plantproof.sh · the upgrade to this tree's schema step with OLD data planted (an independent run's leftovers), in plain containers.
#   shared/deploy/proofs/plantproof.sh snap <dir>   (where git is) the tree of the previous step (the ledger's commit PREV below) into <dir>
#   shared/deploy/proofs/plantproof.sh run  <dir>   a capped Postgres (PGIMAGE, default postgres:17.12); the previous step's core installed and
#        its API started from <dir>; core/tests/api/records/test_old_data.py plant writes the old shapes through that API; this tree's image runs its
#        own `migrate` (the real path: shared/deploy/run/migrate, migration file and all) as a superuser; this tree's API starts; every
#        core_*_check must be 0, plant_test.py check must pass, rights_test must pass, and replay of the record equals the links.
# The stand database is installed by core/install.sh, so its step is recorded first by hand (migrate's documented adopt path).
# Capped, uniquely named, removed on exit, self-delete timer (PLANTPROOF_TTL s, 3600). Exit 0 = PASS. Result: results/deploy/plantproof.log
set -uo pipefail
cd "$(dirname "$0")/../../.."
PREV=1b6534d          # main at schema step 16 (the ledger's 16 1b538c1d21478d7a)
# repo split: this tree is brain/ of the repository; a commit from before the split holds it at its top
arch() { T=$(git rev-parse --show-toplevel); if git -C "$T" cat-file -e "$1:open" 2>/dev/null; then r="$1:open"; else r="$1^{tree}"; fi; shift; git -C "$T" archive "$r" "$@"; }
if [ "${1:-}" = snap ]; then D=${2:?dir}; rm -rf "$D"; mkdir -p "$D"; arch $PREV | tar -x -C "$D"; echo "snap: step $(cat "$D/deploy/SCHEMA_SEQ") = $PREV"; exit 0; fi
[ "${1:-}" = run ] || { sed -n 2,9p "$0"; exit 2; }
OLD=$(cd "${2:?dir}" && pwd); NEW=$(pwd); OUT=results/deploy; mkdir -p $OUT; LOG=$OUT/plantproof.log; : > $LOG
N=plant-$(date -u +%H%M%S)-$$; IMG=brain-plant:$N; TTL=${PLANTPROOF_TTL:-3600}; PORT=$((23000 + $$ % 500)); PY=${PY:-$NEW/.venv/bin/python}
TMP=$(mktemp -d); KEYS=$TMP/keys; mkdir -p $KEYS
say() { echo "plantproof: $*" | tee -a $LOG; }
cleanup() { [ -n "${API:-}" ] && kill $API 2>/dev/null; docker rm -f $N >/dev/null 2>&1; docker rmi $IMG >/dev/null 2>&1; rm -rf "$TMP"; }
trap cleanup EXIT
fail() { say "FAIL $*"; exit 1; }
nohup sh -c "sleep $TTL; docker rm -f $N; docker rmi $IMG" >/dev/null 2>&1 &
[ "$(cat $OLD/deploy/SCHEMA_SEQ)" = $(( $(tail -1 core/sql/steps/ledger | cut -d' ' -f1) - 1 )) ] || fail "the snapshot is step $(cat $OLD/deploy/SCHEMA_SEQ), this tree $(tail -1 core/sql/steps/ledger | cut -d' ' -f1)"
docker build -q --memory 2g -f core/Dockerfile --build-arg BRAIN_BUILD=$N -t $IMG . >$TMP/b.log 2>&1 || { cat $TMP/b.log; fail "image build"; }
docker run -d --rm --name $N --cpus 2 --memory 2g --memory-swap 2g -e POSTGRES_USER=spike -e POSTGRES_PASSWORD=spike -p 127.0.0.1:$PORT:5432 \
  ${PGIMAGE:-postgres:17.12} -c synchronous_commit=on >/dev/null || fail "postgres"
for i in $(seq 90); do docker exec $N psql -h 127.0.0.1 -U spike -qtc 'select 1' >/dev/null 2>&1 && break; sleep 1; done; sleep 2
for i in $(seq 30); do docker exec $N psql -h 127.0.0.1 -U spike -qtc 'select 1' >/dev/null 2>&1 && break; sleep 1; done
say "$(docker exec $N postgres -V)"
Q() { docker exec -i $N psql -U spike -d brain -X -qtA -v ON_ERROR_STOP=1 "$@"; }
docker exec $N psql -U spike -qc "CREATE DATABASE brain"
export PSQL="docker exec -i $N psql -U spike -q -v ON_ERROR_STOP=1"
(cd $OLD && BOOTSTRAP_FIXTURE=1 CORE_APP_PASSWORD=spike core/install.sh brain >/dev/null && cd fixtures/core-company && ./load.sh brain >/dev/null) || fail "install of step $(cat $OLD/deploy/SCHEMA_SEQ)"
api() { START="$PY -m core.api.server.app"; [ -f $1/core/api/server.py ] && START="$PY $1/core/api/server.py"   # the previous step's own start file
        PYTHONPATH=$1 BRAIN_DSN="host=127.0.0.1 port=$PORT dbname=brain user=core_app password=spike" BRAIN_PUBKEY=$KEYS/signer.pub BRAIN_SIGNER_KEY=$KEYS/signer.key \
          API_PORT=$((PORT + 1000)) WEBAPP_PORT=$((PORT + 1001)) setsid nohup $START > $TMP/api.log 2>&1 < /dev/null & API=$!
        for i in $(seq 30); do curl -sf http://127.0.0.1:$((PORT + 1000))/v1/health >/dev/null && return 0; sleep 1; done; tail -5 $TMP/api.log; return 1; }
PYTHONPATH=$NEW $PY -m core.api.request.caller_tokens keygen $KEYS >/dev/null
E="BRAIN_API=http://127.0.0.1:$((PORT + 1000)) BRAIN_SIGNER_KEY=$KEYS/signer.key"
api $OLD || fail "API of the previous step"
env $E $PY $NEW/core/tests/api/records/test_old_data.py plant $TMP/state.json >> $LOG 2>&1 || fail "planting (see $LOG)"
kill $API; API=; sleep 1
sha=$(cd $OLD && { sha256sum core/sql/[0-9]*.sql 2>/dev/null || shasum -a 256 core/sql/[0-9]*.sql; } | { sha256sum 2>/dev/null || shasum -a 256; } | cut -c1-16)
Q < shared/deploy/sql/bookkeeping.sql && Q -c "INSERT INTO brain_deploy.schema_version(seq, sql_sha, build, compat_min) VALUES ($(cat $OLD/deploy/SCHEMA_SEQ), '$sha', 'plantproof-adopt', $(cat $OLD/deploy/SCHEMA_SEQ))" \
  || fail "recording the installed step"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $N)
docker run --rm --cpus 1 --memory 512m -e MIGRATE_DSN="host=$IP dbname=brain user=spike password=spike" $IMG migrate >> $LOG 2>&1 || fail "migrate (see $LOG)"
say "$(grep 'migrate: applied' $LOG | tail -1)"
bad=0; for f in $(Q -c "SELECT proname FROM pg_proc WHERE proname ~ '^core_[a-z_]*check\$' AND pronargs = 0 ORDER BY 1"); do
  v=$(Q -c "SET ROLE core_owner" -c "SELECT $f()"); say "$f = $v"; [ "$v" = 0 ] || bad=1; done
[ $bad = 0 ] || fail "a check is not 0 after the migration"
api $NEW || fail "API of this step"
env $E $PY $NEW/core/tests/api/records/test_old_data.py check $TMP/state.json >> $LOG 2>&1; rc=$?; say "$(tail -1 $LOG)"; [ $rc = 0 ] || fail "old data not repaired (see $LOG)"
r=$(env $E timeout 300 $PY $NEW/core/tests/api/records/test_rights.py 2>&1 | grep -E '^FAIL|^rights [0-9]+/[0-9]+' | tail -4); say "rights on the upgraded database: $r"; [[ "$r" == rights* ]] || fail rights
d=$(Q -c "SET ROLE core_owner" -c "SELECT count(*) FROM ((SELECT src,dst,kind FROM link EXCEPT SELECT src,dst,kind FROM link_replayed) UNION ALL (SELECT src,dst,kind FROM link_replayed EXCEPT SELECT src,dst,kind FROM link)) d")
say "replay == links: $d differences"; [ "$d" = 0 ] || fail replay
say PASS

#!/bin/bash
# shared/deploy/proofs/imagecheck.sh · the image must start. Called by `shared/checks/check release`; runs alone from the repository root.
#   1. builds the image from this tree (core/Dockerfile),
#   2. starts a throwaway postgres:17.12 (production's major; the schema seal is recorded on it and shared/checks/gates/seal refuses any
#      other major) on docker's DEFAULT bridge (no custom network: the build host has no free pools),
#   3. creates core_app WITH a password the way the chart's Postgres does (shared/deploy/proofs/postgres-local.yaml): migrate never sets it
#      (core/sql/logins.sql creates core_app without one), so without this step the API cannot log in,
#   4. runs `migrate` on the empty database with FIRST_OPERATOR_EMAIL (the real install path, not the stand fixture); the operator
#      is the id migrate prints,
#   4b. digests the fresh schema and requires it equal to schema.seal.json (shared/checks/gates/seal check-schema),
#   4c. runs `migrate` again on that database: it must say there is nothing to do and leave every row and the schema as they were,
#   5. starts `api` with BRAIN_DSN as core_app and requires /readyz 200 with schema == the last step of core/sql/steps/ledger and /healthz 200,
#   6. and a read as the owner (GET /v1/node/<owner>) on that new brain answers 200 with that node: the install writes the Limits
#      record every read needs (core/sql/first-operator.sql), so a new brain works before any package is installed.
# Everything is capped (--cpus/--memory), uniquely named, removed on exit, and has a self-delete timer (IMAGECHECK_TTL s, 900).
# KEEP=1 leaves the containers and prints their names (they still self-delete at the TTL). Exit 0 = PASS.
set -uo pipefail
cd "$(dirname "$0")/../../.."
N=imgchk-$(date -u +%H%M%S)-$$; IMG=brain-imgchk:$N; TTL=${IMAGECHECK_TTL:-900}
PW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'); APW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
TMP=$(mktemp -d); SEQ=$(tail -1 core/sql/steps/ledger | cut -d' ' -f1)
say() { echo "imagecheck: $*"; }
cleanup() { [ "${KEEP:-}" = 1 ] && { say "KEEP=1: $N-pg $N-api $IMG left (self-delete in ${TTL}s)"; return; }
  docker rm -f $N-pg $N-api >/dev/null 2>&1; docker rmi $IMG >/dev/null 2>&1; rm -rf "$TMP"; }
trap cleanup EXIT
fail() { say "FAIL $*"; docker logs --tail 20 $N-api 2>&1 | sed 's/^/  api: /'; exit 1; }
# self-delete even if this shell dies: a detached timer removes only our two names and our image tag
nohup sh -c "sleep $TTL; docker rm -f $N-pg $N-api; docker rmi $IMG" >/dev/null 2>&1 &

python3 shared/checks/gates/seal check || fail "seal (shared/checks/gates/seal check): the core differs from its seal"   # FIRST: the closed core, before anything is built
docker build -q --memory 2g -f core/Dockerfile --build-arg BRAIN_BUILD=$N -t $IMG . >"$TMP/build.log" 2>&1 || { cat "$TMP/build.log"; fail "image build"; }
docker run -d --name $N-pg --cpus 1 --memory 1g --memory-swap 1g -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=state \
  ${PGIMAGE:-postgres:17.12} ${PGARGS_EXTRA:-} -c synchronous_commit=on >/dev/null || fail "postgres start"
for i in $(seq 60); do docker exec $N-pg pg_isready -U postgres -d state -q 2>/dev/null && break; [ $i = 60 ] && fail "postgres not ready"; sleep 1; done
sleep 2   # the image's entrypoint restarts postgres once after initdb
for i in $(seq 30); do docker exec $N-pg psql -U postgres -d state -Atqc "select 1" >/dev/null 2>&1 && break; sleep 1; done
python3 shared/checks/gates/seal pg-major "$(docker exec $N-pg psql -U postgres -d state -Atqc 'show server_version_num')" || fail "PostgreSQL major (PGIMAGE=${PGIMAGE:-postgres:17.12}): not the one the schema seal is pinned to"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $N-pg); [ -n "$IP" ] || fail "no bridge address"
docker exec $N-pg psql -U postgres -d state -qc "CREATE ROLE core_app LOGIN CONNECTION LIMIT 40 PASSWORD '$APW'" || fail "core_app"

docker run --rm --name $N-mig --cpus 1 --memory 512m -e MIGRATE_DSN="host=$IP dbname=state user=postgres password=$PW" \
  -e FIRST_OPERATOR_EMAIL=owner@imagecheck.example $IMG migrate >"$TMP/migrate.log" 2>&1 || { cat "$TMP/migrate.log"; fail "migrate"; }
say "$(tail -1 "$TMP/migrate.log")"
ADMIN=$(sed -n 's/^migrate: first operator \([0-9a-f-]\{36\}\) named by .*/\1/p' "$TMP/migrate.log"); [ -n "$ADMIN" ] || { cat "$TMP/migrate.log"; fail "migrate printed no operator id"; }
[ "$(docker exec $N-pg psql -U postgres -d state -Atqc "SELECT value #>> '{}' FROM core_setting WHERE key = 'operator_email'")" = owner@imagecheck.example ] \
  && [ "$(docker exec $N-pg psql -U postgres -d state -Atqc "SELECT core_operator_member('$ADMIN'::uuid) AND (SELECT id FROM core_operator_id) = '$ADMIN'::uuid")" = t ] \
  || fail "the install did not name the operator by its address (core setting operator_email, the operator, its group's first member)"
# the schema seal: the fresh install's tables, columns and functions equal schema.seal.json (shared/checks/gates/schema.py, shared/checks/gates/seal)
docker run --rm --cpus 0.5 --memory 256m --entrypoint python $IMG shared/checks/gates/schema.py "host=$IP dbname=state user=postgres password=$PW" \
  >"$TMP/schema.json" 2>"$TMP/schema.err" || { cat "$TMP/schema.err"; fail "schema digest"; }
[ -n "${SCHEMA_DIGEST_OUT:-}" ] && cp "$TMP/schema.json" "$SCHEMA_DIGEST_OUT"
python3 shared/checks/gates/seal check-schema "$TMP/schema.json" || fail "schema seal (schema.seal.json): the database's tables, columns or functions changed"

# a second migrate on the same database: nothing is pending, so it changes nothing (the dump holds the schema and every row)
dump() { docker exec $N-pg pg_dump -U postgres -d state | grep -vE '^\\(un)?restrict ' | sha256sum; }
BEFORE=$(dump); docker run --rm --name $N-mig --cpus 1 --memory 512m -e MIGRATE_DSN="host=$IP dbname=state user=postgres password=$PW" \
  $IMG migrate >"$TMP/migrate2.log" 2>&1 || { cat "$TMP/migrate2.log"; fail "a second migrate"; }
grep -q "^migrate: at step $SEQ already; nothing to do$" "$TMP/migrate2.log" || { cat "$TMP/migrate2.log"; fail "a second migrate on a database at step $SEQ did not say there is nothing to do"; }
[ "$(dump)" = "$BEFORE" ] || fail "a second migrate changed a database that was already at step $SEQ"
say "$(tail -1 "$TMP/migrate2.log")"

chmod 777 "$TMP"; docker run --rm --cpus 0.5 --memory 256m -v "$TMP":/k --entrypoint python $IMG -m core.api.request.caller_tokens keygen /k >/dev/null || fail "keygen"
docker run -d --name $N-api --cpus 1 --memory 512m -v "$TMP/signer.pub":/keys/signer.pub:ro \
  -e BRAIN_DSN="host=$IP dbname=state user=core_app password=$APW" -e BRAIN_PUBKEY=/keys/signer.pub $IMG api >/dev/null || fail "api start"
AIP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $N-api)
for i in $(seq 60); do
  R=$(curl -s -m 3 -w ' %{http_code}' http://$AIP:8080/readyz 2>/dev/null); [ "${R##* }" = 200 ] && break
  docker inspect -f '{{.State.Running}}' $N-api 2>/dev/null | grep -q true || fail "api exited: $R"; sleep 1; done
[ "${R##* }" = 200 ] || fail "/readyz never 200: $R"
echo "$R" | grep -q "\"schema\": *$SEQ[,}]" || fail "/readyz 200 but not at step $SEQ: $R"
H=$(curl -s -m 3 -w ' %{http_code}' http://$AIP:8080/healthz); [ "${H##* }" = 200 ] || fail "/healthz: $H"
# a new brain (bootstrap only: the owner, "all", the operator's group and the Limits record) answers a read; without a readable
# Limits record it would refuse it 503 (limits.py)
TOK=$(docker run --rm --cpus 0.5 --memory 256m -v "$TMP":/k --entrypoint python $IMG -m core.api.request.caller_tokens issue /k/signer.key $ADMIN 600) || fail "token"
RD=$(curl -s -m 5 -w ' %{http_code}' -H "Authorization: Bearer $TOK" http://$AIP:8080/v1/node/$ADMIN)
[ "${RD##* }" = 200 ] && echo "$RD" | grep -q "\"id\": *\"$ADMIN\"" \
  || fail "a read on a new brain (GET /v1/node/<owner>) must answer 200 with that node: $RD"
say "PASS image $(docker image ls $IMG --format '{{.Size}}'), core_app logs in, /readyz ${R% *}"

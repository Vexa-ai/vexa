#!/bin/bash
# shared/deploy/proofs/upgradeproof.sh · the full multi-step upgrade proof in plain containers (no kind), docker's default bridge.
#   shared/deploy/proofs/upgradeproof.sh snap <dir>   (where git is) write core/sql of every schema step into <dir>/<k>/core/sql, hash-checked
#   shared/deploy/proofs/upgradeproof.sh run  <dir>   build one image per step k=1..SCHEMA_SEQ (this tree's code, core/sql of step k,
#        SCHEMA_SEQ=k, no step files above k); install at step 1 (the oldest the migrations allow: core/sql of that step, stand
#        fixture); then for each k: the in-container loader (shared/deploy/proofs/loadloop.py: reads + idempotent writes) runs against the
#        API of step k-1 WHILE migrate of image k moves the database to k; every confirmed write is present exactly once;
#        verify (core_*_check) passes; the API of image k becomes ready at schema k. At the top: roll back to the API of step
#        k-1 under load (forward-only schema, compat_min), ready, nothing lost, verify passes.
# Not proven here (shared/deploy/proofs/prove.sh on kind proves it for one step): a rolling swap behind a Service. Here the old API keeps
# serving through each migrate and the new one starts after it; there is no load balancer between them.
# Capped, uniquely named, removed on exit, self-delete timer (UPGRADEPROOF_TTL s, 3600). Result: results/deploy/upgradeproof.json
set -uo pipefail
cd "$(dirname "$0")/../../.."
# step -> a commit whose core/sql has the ledger's hash for that step (shared/deploy/SCHEMA_SQL; checked by `snap`)
STEPS="1:a6de967 2:efaa975 3:0d6512f 4:a69cd60 5:d51dae9 6:f3cd09c 7:f8eb5bf 8:aabdaaf 9:cab4b4a 10:c067b6e 11:607cb10 12:8ed8b5f 13:94f213e"
H() { (cd "$1" && { command -v sha256sum >/dev/null && sha256sum core/sql/[0-9]*.sql | sha256sum || shasum -a 256 core/sql/[0-9]*.sql | shasum -a 256; } | cut -c1-16); }
# repo split: this tree is brain/ of the repository; a commit from before the split holds it at its top
arch() { T=$(git rev-parse --show-toplevel); if git -C "$T" cat-file -e "$1:open" 2>/dev/null; then r="$1:open"; else r="$1^{tree}"; fi; shift; git -C "$T" archive "$r" "$@"; }
if [ "${1:-}" = snap ]; then
  D=${2:?dir}; for sc in $STEPS; do k=${sc%%:*}; c=${sc#*:}; rm -rf "$D/$k"; mkdir -p "$D/$k"; arch $c core/sql | tar -x -C "$D/$k"
    want=$(awk -v k=$k '$1==k{print $2}' shared/deploy/SCHEMA_SQL); got=$(H "$D/$k"); [ "$got" = "$want" ] || { echo "snap: step $k $c is $got, ledger $want"; exit 1; }
    echo "snap: step $k = $c ($got)"; done; exit 0; fi
[ "${1:-}" = run ] || { sed -n 2,12p "$0"; exit 2; }
SNAP=$(cd "${2:?dir}" && pwd); SEQ=$(cat shared/deploy/SCHEMA_SEQ); OUT=results/deploy; mkdir -p $OUT
N=upg-$(date -u +%H%M%S)-$$; IMG=brain-upg-$N; TTL=${UPGRADEPROOF_TTL:-3600}; LOADS=${LOAD_SECS:-45}
PW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'); APW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
TMP=$(mktemp -d); chmod 777 "$TMP"; R=()
say() { echo "== $(date -u +%H:%M:%SZ) $*"; }
rec() { R+=("{\"step\":\"$1\",\"ok\":$2,\"note\":$(printf '%s' "$3" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')}"); echo "   -> $1: $([ $2 = true ] && echo OK || echo FAIL) $3"; }
names() { docker ps -a --format '{{.Names}}' | grep "^$N-" ; }
cleanup() { for c in $(names); do docker rm -f $c >/dev/null 2>&1; done; for k in $(seq 1 $SEQ); do docker rmi $IMG:$k >/dev/null 2>&1; done; rm -rf "$TMP"; }
trap cleanup EXIT
nohup sh -c "sleep $TTL; docker ps -a --format '{{.Names}}' | grep '^$N-' | xargs -r docker rm -f; for k in \$(seq 1 $SEQ); do docker rmi $IMG:\$k; done" >/dev/null 2>&1 &
ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $1; }
PSQL() { docker exec -i $N-pg psql -U postgres -d state -X -q -At -v ON_ERROR_STOP=1 "$@"; }
finish() { local body="$(IFS=,; echo "${R[*]}")" ok bad pass
  ok=$(echo "$body" | grep -o '"ok":true' | wc -l | tr -d ' '); bad=$(echo "$body" | grep -o '"ok":false' | wc -l | tr -d ' ')
  [ "$bad" = 0 ] && [ "$ok" -gt 0 ] && pass=true || pass=false
  echo "{\"at\":\"$(date -u +%FT%TZ)\",\"pass\":$pass,\"steps_ok\":$ok,\"failed\":$bad,\"headline\":\"$([ $pass = true ] && echo PASS || echo FAIL): upgrade 1 to $SEQ under load and rollback to $((SEQ-1)), $ok ok, $bad failed\",\"steps\":[$body]}" >$OUT/upgradeproof.json
  echo "== done: $ok ok, $bad failed -> $OUT/upgradeproof.json"
  [ $pass = true ] || exit 1; exit 0; }

say "images 1..$SEQ"
for k in $(seq 1 $SEQ); do
  ctx=$TMP/ctx$k; mkdir -p $ctx; tar -c --exclude=./results --exclude=./.venv --exclude=./spikes --exclude=./.git . | tar -x -C $ctx
  rm -rf $ctx/core/sql && cp -r "$SNAP/$k/core/sql" $ctx/core/sql && echo $k >$ctx/shared/deploy/SCHEMA_SEQ
  for f in $ctx/shared/deploy/migrations/*.sql; do [ "$(basename $f .sql)" -gt $k ] && rm "$f"; done
  docker build -q --memory 2g -f $ctx/shared/deploy/Dockerfile --build-arg BRAIN_BUILD=step$k -t $IMG:$k $ctx >$TMP/b$k.log 2>&1 || { cat $TMP/b$k.log; rec image-$k false build; finish; }
  rm -rf $ctx
done; rec images true "$SEQ images, core/sql per step from $STEPS"

say "postgres + install at step 1"
docker run -d --name $N-pg --cpus 2 --memory 2g --memory-swap 2g -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=state ${PGIMAGE:-postgres:16} ${PGARGS_EXTRA:-} -c synchronous_commit=on >/dev/null
for i in $(seq 60); do docker exec $N-pg pg_isready -U postgres -d state -q 2>/dev/null && break; sleep 1; done; sleep 2
for i in $(seq 30); do PSQL -c "select 1" >/dev/null 2>&1 && break; sleep 1; done
PIP=$(ip $N-pg); PSQL -c "CREATE ROLE core_app LOGIN CONNECTION LIMIT 40 PASSWORD '$APW'"
MDSN="host=$PIP dbname=state user=postgres password=$PW"
docker run --rm --entrypoint python --cpus 0.5 --memory 256m -v "$TMP":/k $IMG:1 core/api/testsigner.py keygen /k >/dev/null
docker run --rm --name $N-m1 --cpus 1 --memory 512m -e MIGRATE_DSN="$MDSN" -e BOOTSTRAP_FIXTURE=1 $IMG:1 migrate >$OUT/upg-migrate-1.log 2>&1
rec install-1 $([ $? = 0 ] && echo true || echo false) "$(tail -1 $OUT/upg-migrate-1.log)"
api() {   # api <k>: start the API of image k as $N-api<k>, wait until /readyz 200; prints readyz
  docker run -d --name $N-api$1 --cpus 1 --memory 1g -v "$TMP":/keys:ro -e BRAIN_DSN="host=$PIP dbname=state user=core_app password=$APW" \
    -e BRAIN_PUBKEY=/keys/signer.pub $IMG:$1 api >/dev/null
  local a=$(ip $N-api$1) r; for i in $(seq 60); do r=$(curl -s -m 3 -w ' %{http_code}' http://$a:8080/readyz); [ "${r##* }" = 200 ] && break; sleep 1; done; echo "$r"; }
verify() { docker run --rm --cpus 1 --memory 512m -e VERIFY_DSN="$MDSN" $IMG:$1 verify 2>&1 | tr '\n' ' '; }
load() {   # load <k-of-api> <tag> <secs>: loader in its own container against that API; leaves $N-load running
  docker run -d --name $N-load --cpus 0.5 --memory 256m -v "$TMP":/keys:ro -e BRAIN_API=http://$(ip $N-api$1):8080 \
    -e BRAIN_SIGNER_KEY=/keys/signer.key --entrypoint python $IMG:$SEQ /app/shared/deploy/proofs/loadloop.py $3 $2 >/dev/null; }
loadres() {   # -> "reads_ok/fail writes confirmed gave_up | present-once" ; ok when nothing failed, gave up, was lost or doubled
  docker wait $N-load >/dev/null; docker logs $N-load 2>&1 | tail -1 >$TMP/load.json; docker rm $N-load >/dev/null
  python3 - $TMP/load.json $1 <<'PY' >$TMP/load.ids
import json,sys; r=json.load(open(sys.argv[1])); print(",".join("'%s'"%i for i in r["confirmed"]) or "'00000000-0000-0000-0000-000000000000'")
PY
  local have twice; have=$(PSQL -c "SELECT count(*) FROM node WHERE id IN ($(cat $TMP/load.ids))")
  twice=$(PSQL -c "SELECT count(*) FROM (SELECT n.id FROM node n LEFT JOIN fact f ON f.node=n.id AND f.source='loadloop:$1' WHERE n.id IN ($(cat $TMP/load.ids)) GROUP BY n.id HAVING count(f.id)<>1) x")
  python3 - $TMP/load.json $have $twice <<'PY'
import json,sys; r=json.load(open(sys.argv[1])); h,t=int(sys.argv[2]),int(sys.argv[3]); n=len(r["confirmed"])
ok = r["reads_fail"]==0 and r["gave_up"]==0 and h==n and t==0 and n>0
print("%s reads %d ok %d failed; writes %d confirmed, %d attempts failed then retried, %d gave up; present %d of %d, wrong-fact %d; errors %s" % (
  "OK" if ok else "BAD", r["reads_ok"], r["reads_fail"], n, r["write_attempts_fail"], r["gave_up"], h, n, t, r["errors"]))
PY
}
A=$(api 1); rec api-1 $(echo "$A" | grep -q '"schema": 1,' && echo true || echo false) "$A"
rec verify-1 $(V=$(verify 1); echo "$V" | grep -q "verify: PASS" && echo true || echo false) "$(verify 1)"

for k in $(seq 2 $SEQ); do
  KCM=$(awk '/^-- compat_min:/{print $3}' shared/deploy/migrations/$k.sql)
  if [ "${KCM:-1}" -gt $((k-1)) ]; then   # a breaking step: the old code's writes cannot run on it, so the old API's load ends first (a window)
    say "step $((k-1)) -> $k, breaking (compat_min $KCM): the old API's load runs and ends before the migrate"
    load $((k-1)) up$k 10; L=$(loadres up$k)
    if [ $k = 15 ]; then   # B1/B2 data from before step 15: a person in a roster, a group in a workspace, a node created and shared in one batch
      FP=00000000-0000-4000-8000-0000000000ff; FQ=00000000-0000-4000-8000-000000000001   # FQ sorts before FP (the old creator rule's tie)
      PSQL -c "BEGIN; SET LOCAL ROLE core_app; SELECT set_config('core.caller','$FP',true); SELECT core_node_self('{\"kind\":\"Person\"}'); COMMIT;
               BEGIN; SET LOCAL ROLE core_app; SELECT set_config('core.caller','$FQ',true); SELECT core_node_self('{\"kind\":\"Person\"}'); COMMIT;
               BEGIN; SET LOCAL ROLE core_app; SELECT set_config('core.caller','$FP',true);
                 SELECT core_node_key('fx:roster','{}'), core_node_key('fx:group','{}'), core_node_key('fx:ws','{}'), core_node_key('fx:shared','{}');
                 INSERT INTO link (src, dst, kind) VALUES ('$FP', core_key_id('fx:roster'), 5), ('$FP', core_key_id('fx:group'), 1);
                 INSERT INTO link (src, dst, kind) VALUES (core_key_id('fx:group'), core_key_id('fx:ws'), 5), ('$FQ', core_key_id('fx:shared'), 3); COMMIT;" >/dev/null 2>&1
      rec fixtures-14 $([ "$(PSQL -c "SELECT count(*) FROM link WHERE kind = 5 AND (src = '$FP' OR dst IN (SELECT dst FROM link WHERE src = '$FP' AND kind = 5))")" -ge 1 ] && echo true || echo false) "person in a roster, group in a workspace, a node created and shared in one batch"
    fi
    t0=$(date +%s.%N); docker run --rm --name $N-m$k --cpus 1 --memory 512m -e MIGRATE_DSN="$MDSN" $IMG:$k migrate >$OUT/upg-migrate-$k.log 2>&1; mrc=$?
    t1=$(date +%s.%N)
  else
  say "step $((k-1)) -> $k under load"
  load $((k-1)) up$k $LOADS; sleep 5
  t0=$(date +%s.%N); docker run --rm --name $N-m$k --cpus 1 --memory 512m -e MIGRATE_DSN="$MDSN" $IMG:$k migrate >$OUT/upg-migrate-$k.log 2>&1; mrc=$?
  t1=$(date +%s.%N); L=$(loadres up$k)
  fi
  rec migrate-$k $([ $mrc = 0 ] && echo true || echo false) "$(tail -1 $OUT/upg-migrate-$k.log) ($(python3 -c "print('%.1f s'%($t1-$t0))"))"
  rec load-$k $(echo "$L" | grep -q '^OK' && echo true || echo false) "API of step $((k-1)) during migrate to $k: $L"
  if [ $k = 15 ]; then
    B2=$(PSQL -c "SELECT (SELECT count(*) FROM link WHERE kind = 5 AND src = '$FP') + (SELECT count(*) FROM link l WHERE l.kind = 5 AND EXISTS (SELECT 1 FROM link m WHERE m.dst = l.src AND m.kind = 1)) + core_containment_check()")
    rec b2-15 $([ "$B2" = 0 ] && echo true || echo false) "after migrate 15: the person's roster link and the group's workspace link are ended, containment check 0 ($B2)"
    B1=$(PSQL -c "BEGIN; SELECT set_config('core.caller','$FP',true); SELECT k.holder FROM core_creator k WHERE k.node = core_key_id('fx:shared'); COMMIT;" | grep -E '^[0-9a-f-]{36}$' | head -1)
    rec b1-15 $([ "$B1" = $FP ] && echo true || echo false) "the node created and shared in one batch records its creator from the create record ($B1)"
  fi
  V=$(verify $k); rec verify-$k $(echo "$V" | grep -q "verify: PASS" && echo true || echo false) "$V"
  A=$(api $k); rec api-$k $(echo "$A" | grep -q "\"schema\": $k," && [ "${A##* }" = 200 ] && echo true || echo false) "$A"
  docker rm -f $N-api$((k-1)) >/dev/null
done
SV=$(PSQL -c "SELECT string_agg(seq||':'||sql_sha||':'||compat_min, ' ' ORDER BY seq) FROM brain_deploy.schema_version")
want=$(awk '{printf "%s%s:%s", (NR>1?" ":""), $1, $2}' shared/deploy/SCHEMA_SQL)
rec ledger $([ "$(echo "$SV" | sed 's/:[0-9]*\( \|$\)/\1/g')" = "$want" ] && echo true || echo false) "recorded $SV; ledger $want"

CM=$(awk '/^-- compat_min:/{print $3}' shared/deploy/migrations/$SEQ.sql)
if [ "${CM:-1}" -gt $((SEQ-1)) ]; then   # a breaking step (shared/deploy/README.md § Rollback rule): the older code must NEVER become ready on it
  say "breaking step $SEQ (compat_min $CM): the API of step $((SEQ-1)) must refuse to become ready on schema $SEQ, under load"
  load $SEQ rb $LOADS; sleep 5
  A=$(api $((SEQ-1))); L=$(loadres rb); docker rm -f $N-api$((SEQ-1)) >/dev/null
  rec rollback-refused $([ "${A##* }" != 200 ] && echo true || echo false) "the step-$((SEQ-1)) API on schema $SEQ answered /readyz: $A (rollback = restore from backup)"
  rec load-during $(echo "$L" | grep -q '^OK' && echo true || echo false) "load on the API of step $SEQ while the step-$((SEQ-1)) API tried to start: $L"
  docker rm -f $N-api$SEQ >/dev/null
else
say "rollback: API of step $((SEQ-1)) on schema $SEQ, under load"
load $SEQ rb $LOADS; sleep 5
A=$(api $((SEQ-1))); L=$(loadres rb); docker rm -f $N-api$SEQ >/dev/null   # no load balancer here: the old API is stopped after its load ends
rec rollback $(echo "$A" | grep -q "\"code_step\": $((SEQ-1))" && [ "${A##* }" = 200 ] && echo true || echo false) "$A"
rec load-rollback $(echo "$L" | grep -q '^OK' && echo true || echo false) "load on the API of step $SEQ while the step-$((SEQ-1)) API started on the same database: $L"
load $((SEQ-1)) rb2 20; L=$(loadres rb2); rec load-after-rollback $(echo "$L" | grep -q '^OK' && echo true || echo false) "API of step $((SEQ-1)): $L"
fi
V=$(verify $SEQ); rec verify-rollback $(echo "$V" | grep -q "verify: PASS" && echo true || echo false) "$V"
finish

#!/bin/bash
# shared/deploy/proofs/nsucheck.sh · install and upgrade as a NON-superuser admin, shaped like production's (LOGIN CREATEROLE CREATEDB BYPASSRLS,
# owner of the empty database, not superuser). In plain containers, capped, uniquely named, removed on exit, self-delete timer.
#   shared/deploy/proofs/nsucheck.sh snap <dir>   (where git is) the tree of the previous schema step (PREV below) into <dir>
#   shared/deploy/proofs/nsucheck.sh run  <dir>   as the admin: install with the previous step's image (FIRST_ADMIN up to step 53, FIRST_OPERATOR_EMAIL after), migrate again with it,
#        migrate with this tree's image (moves one step), migrate again (a no-op), verify as the admin and as core_verify, the API as
#        core_app ready at this step. Also: the admin is not a superuser, core_app holds no role, no login gained CREATE on the database.
# PGIMAGE (default postgres:17.12). Exit 0 = PASS. Result: results/deploy/nsucheck.log
set -uo pipefail
cd "$(dirname "$0")/../../.."
PREV=46c4192d8372     # the core at schema step 18
# the schema step of a tree: the last line of its ledger, or the file an older tree keeps it in
seq_of() { if [ -f "$1/core/sql/steps/ledger" ]; then tail -1 "$1/core/sql/steps/ledger" | cut -d" " -f1; else cat "$1/deploy/SCHEMA_SEQ"; fi; }
# repo split: this tree is brain/ of the repository; a commit from before the split holds it at its top
arch() { T=$(git rev-parse --show-toplevel); if git -C "$T" cat-file -e "$1:open" 2>/dev/null; then r="$1:open"; else r="$1^{tree}"; fi; shift; git -C "$T" archive "$r" "$@"; }
if [ "${1:-}" = snap ]; then D=${2:?dir}; rm -rf "$D"; mkdir -p "$D"; arch $PREV | tar -x -C "$D"; echo "snap: step $(seq_of "$D") = $PREV"; exit 0; fi
[ "${1:-}" = run ] || { sed -n 2,8p "$0"; exit 2; }
OLD=$(cd "${2:?dir}" && pwd); SEQ=$(tail -1 core/sql/steps/ledger | cut -d' ' -f1); OUT=results/deploy; mkdir -p $OUT; LOG=$OUT/nsucheck.log; : > $LOG
N=nsu-$(date -u +%H%M%S)-$$; TTL=${NSUCHECK_TTL:-1800}; bad=0
P=$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n'); AP=$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n'); VP=$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')
say() { echo "nsucheck: $*" | tee -a $LOG; }
ok() { if [ "$1" = 0 ]; then say "ok   $2"; else say "FAIL $2"; bad=1; fi; }
cleanup() { docker rm -f $N-pg $N-api >/dev/null 2>&1; docker rmi $N:old $N:new >/dev/null 2>&1; }
trap cleanup EXIT
nohup sh -c "sleep $TTL; docker rm -f $N-pg $N-api; docker rmi $N:old $N:new" >/dev/null 2>&1 &
[ "$(seq_of "$OLD")" = $((SEQ - 1)) ] || { say "FAIL the snapshot is step $(seq_of "$OLD"), this tree $SEQ"; exit 1; }
docker build -q --memory 2g -f $OLD/deploy/Dockerfile --build-arg BRAIN_BUILD=$N-old -t $N:old $OLD >/dev/null || { say "FAIL image of step $((SEQ-1))"; exit 1; }
docker build -q --memory 2g -f core/Dockerfile --build-arg BRAIN_BUILD=$N-new -t $N:new . >/dev/null || { say "FAIL image of step $SEQ"; exit 1; }
docker run -d --name $N-pg --cpus 1 --memory 1g --memory-swap 1g -e POSTGRES_PASSWORD=$P ${PGIMAGE:-postgres:17.12} >/dev/null
for i in $(seq 60); do docker exec $N-pg pg_isready -U postgres -q 2>/dev/null && break; sleep 1; done; sleep 2
for i in $(seq 30); do docker exec $N-pg psql -U postgres -Atqc "select 1" >/dev/null 2>&1 && break; sleep 1; done
say "$(docker exec $N-pg postgres -V)"
docker exec -i $N-pg psql -U postgres -X -q -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE akm LOGIN PASSWORD '$P' CREATEROLE CREATEDB BYPASSRLS;
CREATE DATABASE state OWNER akm;
SQL
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $N-pg)
A="host=$IP dbname=state user=akm password=$P"
AQ() { docker exec -i -e PGPASSWORD=$P $N-pg psql -h 127.0.0.1 -U akm -d state -X -qtA -v ON_ERROR_STOP=1 "$@"; }
AQ -c "CREATE ROLE core_app LOGIN CONNECTION LIMIT 40 PASSWORD '$AP'"   # the deployer's act, as the admin
# the install runs the previous step's image: up to step 53 it names the first admin by id (FIRST_ADMIN), from step 54 by address
mig() { docker run --rm --cpus 1 --memory 512m -e MIGRATE_DSN="$A" -e FIRST_ADMIN=11111111-1111-4111-8111-111111111111 -e FIRST_OPERATOR_EMAIL=owner@nsucheck.example $1 migrate 2>&1 | tee -a $LOG | tail -1; return ${PIPESTATUS[0]}; }
o=$(mig $N:old); ok $? "install at step $((SEQ-1)) as the admin: $o"
o=$(mig $N:old); say "note migrate again with step $((SEQ-1))'s image: $o (rc $?; before step 18 this was «permission denied for database»)"
migl() { docker run --rm --cpus 1 --memory 512m -e MIGRATE_DSN="$A" -e APP_CONN_LIMIT=12 -e DB_CONN_LIMIT=15 $1 migrate 2>&1 | tee -a $LOG | tail -1; return ${PIPESTATUS[0]}; }
o=$(migl $N:new); r=$?; ok $([ $r = 0 ] && [[ "$o" == *"installed"* || "$o" == *"nothing to do"* || $(grep -c "applied step $SEQ" $LOG) -ge 1 ]] && echo 0 || echo 1) "migrate to step $SEQ as the admin: $(grep "applied step" $LOG | tail -1)"
o=$(mig $N:new); ok $([ $? = 0 ] && [[ "$o" == *"nothing to do"* ]] && echo 0 || echo 1) "migrate again at step $SEQ is a clean no-op: $o"
l=$(AQ -c "SELECT (SELECT rolconnlimit FROM pg_roles WHERE rolname='core_app') || '/' || (SELECT datconnlimit FROM pg_database WHERE datname='state')"); ok $([ "$l" = "12/15" ] && echo 0 || echo 1) "migrate set the connection limits core_app/state to 12/15 ($l)"
AQ -c "ALTER ROLE core_verify PASSWORD '$VP'" 2>&1 | tee -a $LOG; ok ${PIPESTATUS[0]} "the admin sets core_verify's password (the deployer's act)"
o=$(docker run --rm --cpus 0.5 --memory 256m -e VERIFY_DSN="$A" $N:new verify 2>&1 | tail -1); ok $([ "$o" = "verify: PASS" ] && echo 0 || echo 1) "verify as the admin: $o"
o=$(docker run --rm --cpus 0.5 --memory 256m -e VERIFY_DSN="host=$IP dbname=state user=core_verify password=$VP" $N:new verify 2>&1 | tail -1); ok $([ "$o" = "verify: PASS" ] && echo 0 || echo 1) "verify as core_verify: $o"
s=$(AQ -c "SELECT rolsuper FROM pg_roles WHERE rolname='akm'"); ok $([ "$s" = f ] && echo 0 || echo 1) "the admin is not a superuser ($s)"
m=$(AQ -c "SELECT count(*) FROM pg_auth_members m JOIN pg_roles u ON u.oid=m.member WHERE u.rolname IN ('core_app','core_verify')"); ok $([ "$m" = 0 ] && echo 0 || echo 1) "core_app and core_verify hold no role ($m)"
c=$(AQ -c "SELECT string_agg(r.rolname, ',') FROM pg_roles r WHERE r.rolcanlogin AND has_database_privilege(r.oid, 'state', 'CREATE') AND NOT r.rolsuper"); ok $([ -z "$c" ] && echo 0 || echo 1) "no non-superuser login may CREATE in the database (${c:-none})"
TMP=$(mktemp -d); chmod 777 $TMP; docker run --rm --cpus 0.5 --memory 256m -v $TMP:/k --entrypoint python $N:new -m core.api.request.caller_tokens keygen /k >/dev/null
docker run -d --name $N-api --cpus 1 --memory 512m -v $TMP/signer.pub:/keys/signer.pub:ro -e BRAIN_PUBKEY=/keys/signer.pub \
  -e BRAIN_DSN="host=$IP dbname=state user=core_app password=$AP" $N:new api >/dev/null
AIP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $N-api); rz=""
for i in $(seq 40); do rz=$(curl -sf -m 3 http://$AIP:8080/readyz 2>/dev/null) && break; sleep 1; done; rm -rf $TMP
ok $(echo "$rz" | grep -q "\"schema\": *$SEQ[,}]" && echo 0 || echo 1) "the API as core_app is ready at step $SEQ: $rz"
[ $bad = 0 ] && { say PASS; exit 0; } || { say FAIL; exit 1; }

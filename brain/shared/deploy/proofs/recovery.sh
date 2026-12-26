#!/bin/bash
# shared/deploy/proofs/recovery.sh · point-in-time recovery, proven in plain containers on docker's default bridge (the install rule it proves
# is in shared/deploy/README.md § Point-in-time recovery).
#   1. postgres:16 with wal_level=replica, archive_mode=on, archive_command copying each finished WAL segment to an archive volume
#   2. the core installed by this image's migrate (stand fixture), verify passes
#   3. a base backup (pg_basebackup) while it runs
#   4. write KEEP (a node + fact through brain-api as the operator), read the server clock = the target moment, write GONE the same way
#   5. switch WAL so the segment is archived; stop the server
#   6. a NEW server from the base backup + archive with recovery_target_time = the moment, promote
#   7. KEEP is there, GONE is not, verify (core_*_check) passes on the restored copy, the API of this image is ready on it.
# Capped, uniquely named, removed on exit (containers and volumes), self-delete timer (RECOVERY_TTL s, 1800).
set -uo pipefail
cd "$(dirname "$0")/../../.."
N=pitr-$(date -u +%H%M%S)-$$; IMG=brain-pitr:$N; TTL=${RECOVERY_TTL:-1800}; OUT=results/deploy; mkdir -p $OUT
PW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'); APW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
TMP=$(mktemp -d); chmod 777 "$TMP"; R=()
rec() { R+=("{\"step\":\"$1\",\"ok\":$2,\"note\":$(printf '%s' "$3" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')}"); echo "   -> $1: $([ $2 = true ] && echo OK || echo FAIL) $3"; }
cleanup() { docker rm -f $N-pg $N-pg2 $N-api >/dev/null 2>&1; docker volume rm $N-data $N-arch $N-base >/dev/null 2>&1; docker rmi $IMG >/dev/null 2>&1; rm -rf "$TMP"; }
trap cleanup EXIT
nohup sh -c "sleep $TTL; docker rm -f $N-pg $N-pg2 $N-api; docker volume rm $N-data $N-arch $N-base; docker rmi $IMG" >/dev/null 2>&1 &
ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $1; }
P() { docker exec -i $1 psql -U postgres -d state -X -q -At -v ON_ERROR_STOP=1 "${@:2}"; }
ready() { for i in $(seq 90); do docker exec $1 pg_isready -U postgres -d state -q 2>/dev/null && P $1 -c "select 1" >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
finish() { echo "{\"at\":\"$(date -u +%FT%TZ)\",\"steps\":[$(IFS=,; echo "${R[*]}")]}" >$OUT/recovery.json
  echo "== done: $(grep -o '"ok":true' $OUT/recovery.json | wc -l) ok, $(grep -o '"ok":false' $OUT/recovery.json | wc -l) failed -> $OUT/recovery.json"
  grep -q '"ok":false' $OUT/recovery.json && exit 1; exit 0; }

docker build -q --memory 2g -f core/Dockerfile --build-arg BRAIN_BUILD=$N -t $IMG . >$TMP/b.log 2>&1 || { cat $TMP/b.log; exit 1; }
docker volume create $N-data >/dev/null; docker volume create $N-arch >/dev/null; docker volume create $N-base >/dev/null
docker run --rm -v $N-arch:/archive -v $N-base:/base postgres:16 sh -c 'chown postgres:postgres /archive /base && chmod 700 /base'
ARCH="test ! -f /archive/%f && cp %p /archive/%f"
docker run -d --name $N-pg --cpus 1 --memory 1g --memory-swap 1g -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=state \
  -v $N-data:/var/lib/postgresql/data -v $N-arch:/archive -v $N-base:/base postgres:16 \
  -c synchronous_commit=on -c wal_level=replica -c archive_mode=on -c "archive_command=$ARCH" -c archive_timeout=60 >/dev/null
sleep 3; ready $N-pg || { rec postgres false "not ready"; finish; }
PIP=$(ip $N-pg); MDSN="host=$PIP dbname=state user=postgres password=$PW"
P $N-pg -c "CREATE ROLE core_app LOGIN PASSWORD '$APW'"
docker run --rm --cpus 1 --memory 512m -e MIGRATE_DSN="$MDSN" -e BOOTSTRAP_FIXTURE=1 $IMG migrate >$TMP/m.log 2>&1; rec install $([ $? = 0 ] && echo true || echo false) "$(tail -1 $TMP/m.log); $(P $N-pg -c 'SHOW archive_mode') archive"
docker exec -u postgres $N-pg pg_basebackup -U postgres -D /base/b -X none -c fast >$TMP/bb.log 2>&1; rec basebackup $([ $? = 0 ] && echo true || echo false) "$(du -sh $TMP 2>/dev/null | cut -f1) $(docker exec $N-pg du -sh /base/b | cut -f1) base"

docker run --rm --entrypoint python --cpus 0.5 --memory 256m -v "$TMP":/k $IMG -m core.api.request.caller_tokens keygen /k >/dev/null
docker run -d --name $N-api --cpus 1 --memory 512m -v "$TMP":/keys:ro -e BRAIN_DSN="host=$PIP dbname=state user=core_app password=$APW" -e BRAIN_PUBKEY=/keys/signer.pub $IMG api >/dev/null
AIP=$(ip $N-api); for i in $(seq 60); do curl -sf -m 3 http://$AIP:8080/readyz >/dev/null && break; sleep 1; done
W() {   # W <tag>: one batch {node, fact} through brain-api as the operator; prints the node id
  docker run --rm --cpus 0.5 --memory 256m -v "$TMP":/keys:ro -e BRAIN_API=http://$AIP:8080 -e BRAIN_SIGNER_KEY=/keys/signer.key --entrypoint python $IMG -c "
import json, sys, uuid; from core.tests.client import call, token; from core.api.records.keys import fid
n=str(uuid.uuid4()); st,b=call('POST','/v1/batch',{'ops':[{'op':'node','id':n,'body':json.dumps({'kind':'pitrprobe','tag':'$1'})},{'op':'fact','node':n,'body':{'kind':'pitrprobe','tag':'$1'},'source':'pitr:$1'}]},tok=token(fid(1),600))
assert st==200, (st,b); print(n)"; }
KEEP=$(W keep) || { rec write-keep false "$KEEP"; finish; }
sleep 1; T=$(P $N-pg -c "SELECT now()"); sleep 1
GONE=$(W gone) || { rec write-gone false "$GONE"; finish; }
P $N-pg -c "SELECT pg_switch_wal()" >/dev/null; sleep 3
rec writes true "keep=$KEEP before $T, gone=$GONE after; both present on the source: $(P $N-pg -c "SELECT count(*) FROM node WHERE id IN ('$KEEP','$GONE')")"
LAST=$(P $N-pg -c "SELECT last_archived_wal||' failed='||failed_count FROM pg_stat_archiver"); docker rm -f $N-api >/dev/null
docker stop -t 20 $N-pg >/dev/null; rec archive true "last archived $LAST; source stopped"

# restore: a fresh data volume from the base backup, restore_command from the archive, stop at T, promote
docker run --rm -u postgres -v $N-base:/base -v $N-data:/data postgres:16 sh -c "rm -rf /data/* && cp -a /base/b/. /data/ && touch /data/recovery.signal && cat >>/data/postgresql.auto.conf <<EOF
restore_command = 'cp /archive/%f %p'
recovery_target_time = '$T'
recovery_target_action = 'promote'
EOF" || { rec restore-prep false "copy"; finish; }
docker run -d --name $N-pg2 --cpus 1 --memory 1g --memory-swap 1g -v $N-data:/var/lib/postgresql/data -v $N-arch:/archive postgres:16 -c synchronous_commit=on >/dev/null
sleep 3; ready $N-pg2 || { docker logs --tail 30 $N-pg2; rec restore false "not ready"; finish; }
for i in $(seq 30); do [ "$(P $N-pg2 -c 'SELECT pg_is_in_recovery()')" = f ] && break; sleep 1; done
LOG=$(docker logs $N-pg2 2>&1 | grep -E "recovery stopping|selected new timeline|archive recovery complete" | tr '\n' ' ')
K=$(P $N-pg2 -c "SELECT count(*) FROM node WHERE id='$KEEP'"); G=$(P $N-pg2 -c "SELECT count(*) FROM node WHERE id='$GONE'")
KF=$(P $N-pg2 -c "SELECT count(*) FROM fact WHERE source='pitr:keep'"); GF=$(P $N-pg2 -c "SELECT count(*) FROM fact WHERE source='pitr:gone'")
rec pitr $([ "$K" = 1 ] && [ "$KF" = 1 ] && [ "$G" = 0 ] && [ "$GF" = 0 ] && echo true || echo false) "restored to $T: keep node $K fact $KF, gone node $G fact $GF | $LOG"
P2IP=$(ip $N-pg2)
V=$(docker run --rm --cpus 1 --memory 512m -e VERIFY_DSN="host=$P2IP dbname=state user=postgres password=$PW" $IMG verify 2>&1 | tr '\n' ' ')
rec verify-restored $(echo "$V" | grep -q "verify: PASS" && echo true || echo false) "$V"
docker run -d --name $N-api --cpus 1 --memory 512m -v "$TMP":/keys:ro -e BRAIN_DSN="host=$P2IP dbname=state user=core_app password=$APW" -e BRAIN_PUBKEY=/keys/signer.pub $IMG api >/dev/null
AIP=$(ip $N-api); for i in $(seq 60); do RZ=$(curl -s -m 3 -w ' %{http_code}' http://$AIP:8080/readyz); [ "${RZ##* }" = 200 ] && break; sleep 1; done
rec api-on-restored $([ "${RZ##* }" = 200 ] && echo true || echo false) "$RZ"
finish

#!/bin/bash
# shared/deploy/proofs/connstandcheck.sh · shared/deploy/proofs/test/brokerconn_stand_test.py on plain docker: the runtime image on a
# throwaway postgres:17, migrated fresh with the stand fixture, one brain-api, the seeds loaded through the API, then the broker booted
# on the host (main.build_app, production's settings, no VEXA_BROKER_GMAIL_MAILBOXES) against that core: with and without the one `see`
# link operator:connections -> the broker's identity. Capped, uniquely named, removed on exit, self-delete timer (CONNSTAND_TTL s,
# 1800). IMG=<image> reuses a built image. PY=<python with the broker's deps> (default: python3). Exit 0 = the test passed.
set -uo pipefail
cd "$(dirname "$0")/../../.."
SEED=${PKG_SEED:?set PKG_SEED: the stand seed folder, whose load.py seeds the stand}   # mounted at /seed/stand-seed, this tree at /open: the loader reaches the core as ../../open
N=cnstd-$(date -u +%H%M%S)-$$; TTL=${CONNSTAND_TTL:-1800}; OWN=0; PY=${PY:-python3}
hex() { head -c $1 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
PW=$(hex 16); APW=$(hex 16)
TMP=$(mktemp -d); chmod 777 "$TMP"; OUT=${OUT:-results/deploy}; mkdir -p $OUT
say() { echo "connstandcheck: $*"; }
ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $1; }
if [ -z "${IMG:-}" ]; then IMG=brain-cnstd:$N; OWN=1; fi
cleanup() { [ "${KEEP:-0}" = 1 ] && { say "KEEP=1: stand $N left up (self-deletes after ${TTL}s)"; return; }; docker rm -f $N-pg $N-api >/dev/null 2>&1; [ $OWN = 1 ] && docker rmi $IMG >/dev/null 2>&1; rm -rf "$TMP"; }
trap cleanup EXIT
fail() { say "FAIL $*"; docker logs --tail 15 $N-api 2>&1 | sed "s/^/  api: /"; exit 1; }
nohup sh -c "sleep $TTL; docker rm -f $N-pg $N-api; [ $OWN = 1 ] && docker rmi $IMG" >/dev/null 2>&1 &
[ $OWN = 1 ] && { docker build -q --memory 2g -f shared/deploy/Dockerfile --build-arg BRAIN_BUILD=$N -t $IMG . >"$TMP/b.log" 2>&1 || { cat "$TMP/b.log"; fail build; }; }
docker run -d --name $N-pg --cpus 1 --memory 1g --memory-swap 1g -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=state ${PGIMAGE:-postgres:17.12} >/dev/null || fail pg
for i in $(seq 60); do docker exec $N-pg psql -U postgres -d state -Atqc "select 1" >/dev/null 2>&1 && break; sleep 1; done; sleep 2
PIP=$(ip $N-pg); docker exec $N-pg psql -U postgres -d state -qc "CREATE ROLE core_app LOGIN PASSWORD '$APW'" || fail core_app
docker run --rm --cpus 1 --memory 512m -e MIGRATE_DSN="host=$PIP dbname=state user=postgres password=$PW" -e BOOTSTRAP_FIXTURE=1 $IMG migrate >"$TMP/m.log" 2>&1 || { cat "$TMP/m.log"; fail migrate; }
R() { docker run --rm --cpus 1 --memory 512m -v "$TMP":/k -v "$PWD":/src:ro -w /src --entrypoint python $IMG "$@"; }
$PY core/api/testsigner.py keygen "$TMP" >/dev/null && chmod 644 "$TMP/signer.key" || fail keygen   # on the host: the test signs with it too (stand-only key, gone with $TMP)
OPID=$(R -c "import sys;sys.path.insert(0,'core/api');from client import fid;print(fid(1))")
docker run -d --name $N-api --cpus 2 --memory 1g -v "$TMP":/keys:ro -e BRAIN_DSN="host=$PIP dbname=state user=core_app password=$APW" \
  -e BRAIN_PUBKEY=/keys/signer.pub -e DEV_MOCK_SIGNIN=1 -e BRAIN_SIGNER_KEY=/keys/signer.key -e BRAIN_POOL_MAX=6 -e BRAIN_OPERATOR=$OPID \
  $IMG api >/dev/null || fail "api start"
AIP=$(ip $N-api)
for i in $(seq 60); do curl -sf -m 3 http://$AIP:8080/readyz >/dev/null && break; [ $i = 60 ] && fail readyz; sleep 1; done
docker run --rm --network container:$N-api --cpus 1 --memory 512m -v "$TMP":/keys -v "$PWD":/src:ro -v "$PWD":/open:ro -v "$SEED":/seed/stand-seed:ro -w /src -e BRAIN_API=http://127.0.0.1:8080 \
  -e BRAIN_SIGNER_KEY=/keys/signer.key -e BRAIN_OPERATOR=$OPID --entrypoint python $IMG /seed/stand-seed/load.py --out /keys/seed.json >$OUT/connstand-seed.log 2>&1 \
  || { tail -15 $OUT/connstand-seed.log; fail seeds; }
mkdir -p "$TMP/broker"
BRAIN_API=http://$AIP:8080 BRAIN_SIGNER_KEY=$TMP/signer.key BRAIN_OPERATOR=$OPID STAND_DIR=$TMP/broker $PY shared/deploy/proofs/test/brokerconn_stand_test.py >$OUT/connstand.log 2>&1; rc=$?
docker logs $N-api >$OUT/connstand-api.log 2>&1
grep -E "^(ok|FAIL|brokerconn_stand_test)" $OUT/connstand.log
[ $rc = 0 ] && say "PASS brokerconn_stand_test (real core and seeds, the broker's boot path, plain docker)" || fail "brokerconn_stand_test rc=$rc ($OUT/connstand.log)"

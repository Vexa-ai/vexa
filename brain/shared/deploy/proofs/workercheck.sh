#!/bin/bash
# shared/deploy/proofs/workercheck.sh · shared/deploy/proofs/test/worker_test.py on plain docker: the runtime image on a throwaway postgres:17, migrated fresh with
# the stand fixture, TWO brain-api replicas on that one database (each with the worker thread, BRAIN_OPERATOR = the fixture's root),
# the stub broker (shared/deploy/proofs/test/stubbroker.py, broker.v1) on its own address holding only the core's broker public key, the seeds
# loaded through the API, then worker_test from the same image. Capped, uniquely named, removed on exit, self-delete timer
# (WORKERCHECK_TTL s, 2400). IMG=<image> reuses a built image. Exit 0 = worker_test passed.
set -uo pipefail
cd "$(dirname "$0")/../../.."
SEED=${PKG_SEED:?set PKG_SEED: the stand seed folder, whose load.py seeds the stand}   # mounted at /seed/stand-seed, this tree at /open: the loader reaches the core as ../../open
N=wkchk-$(date -u +%H%M%S)-$$; TTL=${WORKERCHECK_TTL:-2400}; OWN=0
PW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'); APW=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
TMP=$(mktemp -d); chmod 777 "$TMP"; OUT=${OUT:-results/deploy}; mkdir -p $OUT
say() { echo "workercheck: $*"; }
ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $1; }
if [ -z "${IMG:-}" ]; then IMG=brain-wkchk:$N; OWN=1; fi
cleanup() { [ "${KEEP:-0}" = 1 ] && { say "KEEP=1: stand $N left up (self-deletes after ${TTL}s)"; return; }; docker rm -f $N-pg $N-api $N-api2 $N-broker >/dev/null 2>&1; [ $OWN = 1 ] && docker rmi $IMG >/dev/null 2>&1; rm -rf "$TMP"; }
trap cleanup EXIT
fail() { say "FAIL $*"; for c in api api2 broker; do docker logs --tail 15 $N-$c 2>&1 | sed "s/^/  $c: /"; done; exit 1; }
nohup sh -c "sleep $TTL; docker rm -f $N-pg $N-api $N-api2 $N-broker; [ $OWN = 1 ] && docker rmi $IMG" >/dev/null 2>&1 &
[ $OWN = 1 ] && { docker build -q --memory 2g -f shared/deploy/Dockerfile --build-arg BRAIN_BUILD=$N -t $IMG . >"$TMP/b.log" 2>&1 || { cat "$TMP/b.log"; fail build; }; }
docker run -d --name $N-pg --cpus 1 --memory 1g --memory-swap 1g -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=state ${PGIMAGE:-postgres:17.12} >/dev/null || fail pg
for i in $(seq 60); do docker exec $N-pg psql -U postgres -d state -Atqc "select 1" >/dev/null 2>&1 && break; sleep 1; done; sleep 2
PIP=$(ip $N-pg); docker exec $N-pg psql -U postgres -d state -qc "CREATE ROLE core_app LOGIN PASSWORD '$APW'" || fail core_app
docker run --rm --cpus 1 --memory 512m -e MIGRATE_DSN="host=$PIP dbname=state user=postgres password=$PW" -e BOOTSTRAP_FIXTURE=1 $IMG migrate >"$TMP/m.log" 2>&1 || { cat "$TMP/m.log"; fail migrate; }
R() { docker run --rm --cpus 1 --memory 512m -v "$TMP":/k -v "$PWD":/src:ro -w /src --entrypoint python $IMG "$@"; }
R core/api/testsigner.py keygen /k >/dev/null || fail keygen
R -c "from cryptography.hazmat.primitives.asymmetric import ed25519; from cryptography.hazmat.primitives import serialization as s
k = ed25519.Ed25519PrivateKey.generate()
open('/k/broker.key','wb').write(k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()))
open('/k/broker.pub','wb').write(k.public_key().public_bytes(s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo))" || fail "broker key"
OPID=$(R -c "import sys;sys.path.insert(0,'core/api');from client import fid;print(fid(1))")
docker run -d --name $N-broker --cpus 0.5 --memory 256m -v "$TMP":/keys:ro -v "$PWD":/src:ro -w /src -e BROKER_CORE_PUB=/keys/broker.pub \
  -e BROKER_BIND=0.0.0.0 -e BROKER_PORT=8099 --entrypoint python $IMG shared/deploy/proofs/test/stubbroker.py >/dev/null || fail "broker start"
BIP=$(ip $N-broker)
A() { docker run -d --name $1 --cpus 2 --memory 1g -v "$TMP":/keys:ro -e BRAIN_DSN="host=$PIP dbname=state user=core_app password=$APW" \
  -e BRAIN_PUBKEY=/keys/signer.pub -e DEV_MOCK_SIGNIN=1 -e BRAIN_SIGNER_KEY=/keys/signer.key -e BRAIN_OPERATOR=$OPID -e WORKER_TICK=1 -e BIND_HOST=0.0.0.0 \
  -e BRAIN_BROKER_URL=http://$BIP:8099 -e BRAIN_BROKER_SIGNING_KEY=/keys/broker.key -e BRAIN_POOL_MAX=6 "${@:2}" $IMG api >/dev/null; }
A $N-api -e WEBAPP_PORT=8081 -e BRAIN_API=http://127.0.0.1:8080 || fail "api start"
A $N-api2 || fail "api2 start"
for c in $N-api $N-api2; do for i in $(seq 60); do docker exec $c python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz', timeout=3)" >/dev/null 2>&1 && break; [ $i = 60 ] && fail "readyz $c"; sleep 1; done; done
A2=$(ip $N-api2)
T() { docker run --rm --network container:$N-api --cpus 1 --memory 512m -v "$TMP":/keys -v "$PWD":/src:ro -v "$PWD":/open:ro -v "$SEED":/seed/stand-seed:ro -w /src -e BRAIN_API=http://127.0.0.1:8080 \
  -e API2=http://$A2:8080 -e WEBAPP=http://127.0.0.1:8081 -e BROKER=http://$BIP:8099 -e BRAIN_SIGNER_KEY=/keys/signer.key -e BRAIN_OPERATOR=$OPID \
  -e TEST_DSN="host=$PIP dbname=state user=core_app password=$APW" \
  --entrypoint python $IMG "$@"; }
T /seed/stand-seed/load.py --out /keys/seed.json >$OUT/workercheck-seed.log 2>&1 || { tail -15 $OUT/workercheck-seed.log; fail seeds; }
rc=0; : >$OUT/workercheck.log
for t in ${WORKER_TESTS:-shared/deploy/proofs/test/worker_test.py shared/deploy/proofs/test/account_worker_test.py}; do   # account_worker_test: (rule 19 by, rule 23)
  T $t >>$OUT/workercheck.log 2>&1 || rc=1
done
for c in api api2 broker; do docker logs $N-$c >$OUT/workercheck-$c.log 2>&1; done
grep -E "^(FAIL|worker_test|account_worker_test)" $OUT/workercheck.log
[ $rc = 0 ] && say "PASS worker_test (two replicas, stub broker, plain docker)" || fail "worker_test rc=$rc ($OUT/workercheck.log)"

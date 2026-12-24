#!/bin/bash
# shared/deploy/proofs/presscheck.sh · shared/deploy/proofs/test/press_stand_test.py on plain docker: the runtime image on a throwaway postgres:17, migrated fresh
# with the stand fixture, TWO brain-api replicas on that one database, both with sign-in on (one shared session key, so a sign-in
# session is the same person on either replica) and the server presses on (BRAIN_BROKER, the three role keys), a broker that
# verifies every call with the press key (shared/deploy/proofs/test/pressbroker.py), the seeds loaded through the API, then the test from the
# same image. What press_test.py checks against a stand-in is checked here against the real database: who a press's target is
# (the link and S.holds as the database answers them) and the keyed write (one node per press across two replicas).
# Capped, uniquely named, removed on exit, self-delete timer (PRESSCHECK_TTL s, 1800). IMG=<image> reuses a built image.
# Exit 0 = press_stand_test passed.
set -uo pipefail
cd "$(dirname "$0")/../../.."
SEED=${PKG_SEED:?set PKG_SEED: the stand seed folder, whose load.py seeds the stand}   # mounted at /seed/stand-seed, this tree at /open: the loader reaches the core as ../../open
N=prchk-$(date -u +%H%M%S)-$$; TTL=${PRESSCHECK_TTL:-1800}; OWN=0
hex() { head -c $1 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
PW=$(hex 16); APW=$(hex 16)
TMP=$(mktemp -d); chmod 777 "$TMP"; OUT=${OUT:-results/deploy}; mkdir -p $OUT
say() { echo "presscheck: $*"; }
ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $1; }
if [ -z "${IMG:-}" ]; then IMG=brain-prchk:$N; OWN=1; fi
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
# stand-only keys, made here and gone with $TMP: the session key (both replicas), the sign-in client secret (never used: no test
# signs in at Google), and one key per broker role (human, sensors, press: all different, as connections.configure demands)
for k in session h s p gsecret; do hex 32 > "$TMP/$k.key"; chmod 644 "$TMP/$k.key"; done
OPID=$(R -c "import sys;sys.path.insert(0,'core/api');from client import fid;print(fid(1))")
ROLE=billing   # the one role of credential-broker.v1 a server press may sign as today (broker_assertion.ROLES less human, sensors): data here, as in the declaration
docker run -d --name $N-broker --cpus 0.5 --memory 256m -v "$TMP":/keys:ro -v "$PWD":/src:ro -w /src -e PRESS_ROLE=$ROLE -e PRESS_KEY_FILE=/keys/p.key \
  -e BROKER_BIND=0.0.0.0 -e BROKER_PORT=8099 --entrypoint python $IMG shared/deploy/proofs/test/pressbroker.py >/dev/null || fail "broker start"
BIP=$(ip $N-broker)
# the sign-in and press settings both replicas AND the test share (the test derives the session cookie's key from the same file)
SIGN=(-e PANEL_ORIGIN=http://127.0.0.1:8080 -e BRAIN_GOOGLE_CLIENT_ID=stand.apps.googleusercontent.com -e BRAIN_GOOGLE_SECRET_FILE=/keys/gsecret.key
      -e BRAIN_GOOGLE_HD=stand.example -e BRAIN_GOOGLE_ALLOW=op@stand.example,a@stand.example,b@stand.example,m@stand.example
      -e BRAIN_GOOGLE_OPERATOR=op@stand.example
      -e BRAIN_SESSION_KEY_FILE=/keys/session.key -e BRAIN_SESSION_EPOCH=1 -e BRAIN_OPERATOR=$OPID)
A() { docker run -d --name $1 --cpus 2 --memory 1g -v "$TMP":/keys:ro -e BRAIN_DSN="host=$PIP dbname=state user=core_app password=$APW" \
  -e BRAIN_PUBKEY=/keys/signer.pub -e DEV_MOCK_SIGNIN=1 -e BRAIN_SIGNER_KEY=/keys/signer.key -e BRAIN_POOL_MAX=6 "${SIGN[@]}" \
  -e BRAIN_BROKER=http://$BIP:8099 -e BRAIN_BROKER_HUMAN_KEY_FILE=/keys/h.key -e BRAIN_BROKER_SENSORS_KEY_FILE=/keys/s.key \
  -e BRAIN_BROKER_PRESS_KEY_FILE=/keys/p.key "${@:2}" $IMG api >/dev/null; }
A $N-api -e WEBAPP_PORT=8081 -e BRAIN_API=http://127.0.0.1:8080 || fail "api start"
A $N-api2 || fail "api2 start"
for c in $N-api $N-api2; do for i in $(seq 60); do curl -sf -m 3 http://$(ip $c):8080/readyz >/dev/null && break; [ $i = 60 ] && fail "readyz $c"; sleep 1; done; done
A2=$(ip $N-api2)
T() { docker run --rm --network container:$N-api --cpus 1 --memory 512m -v "$TMP":/keys -v "$PWD":/src:ro -v "$PWD":/open:ro -v "$SEED":/seed/stand-seed:ro -w /src -e BRAIN_API=http://127.0.0.1:8080 \
  -e API2=http://$A2:8080 -e WEBAPP=http://127.0.0.1:8081 -e BROKER=http://$BIP:8099 -e BRAIN_SIGNER_KEY=/keys/signer.key -e PRESS_ROLE=$ROLE \
  "${SIGN[@]}" --entrypoint python $IMG "$@"; }
T /seed/stand-seed/load.py --out /keys/seed.json >$OUT/presscheck-seed.log 2>&1 || { tail -15 $OUT/presscheck-seed.log; fail seeds; }
T shared/deploy/proofs/test/press_stand_test.py >$OUT/presscheck.log 2>&1; rc=$?
for c in api api2 broker; do docker logs $N-$c >$OUT/presscheck-$c.log 2>&1; done
grep -E "^(FAIL|press_stand_test)" $OUT/presscheck.log
[ $rc = 0 ] && say "PASS press_stand_test (two replicas, real Postgres, a verifying broker, plain docker)" || fail "press_stand_test rc=$rc ($OUT/presscheck.log)"

#!/bin/bash
# The stand. One command brings up a resource-limited Postgres, runs one test of core/tests/runner/root/spikes on it, and removes it.
#   core/tests/runner/root/stand/stand.sh run check     one spike (its own container, its own port, removed afterwards)
#   core/tests/runner/root/stand/stand.sh all           every spike in spikes/, one after another
#   core/tests/runner/root/stand/stand.sh clean         remove any container this stand left behind
#   core/tests/runner/root/stand/stand.sh ls            spikes and their last result
#   KEEP=1 core/tests/runner/root/stand/stand.sh run check   leave the container up afterwards, to look inside (it still self-destructs)
# A spike is a folder spikes/<id>-<name>/ (id = the folder's first word, e.g. check) with PASS.md (question + pass line, written before the run),
# run.sh (the test), and optionally stand.env (CPUS, MEM, SHM, SB, PGARGS, MAXLIFE).
# run.sh gets PGHOST PGPORT PGUSER PGPASSWORD, PSQL (psql inside the container), PY (the venv python),
# FIXTURE (stand/fixture.sh: load a named, seeded data set and verify its checksum), LIB (shared harness), RESULTS (folder; it must write $RESULTS/<ID>.json with a "pass" field), SPIKE (the id, upper case).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
LABEL=core-state-1120
mkdir -p "$ROOT/results"

venv() {
  if [ ! -x "$ROOT/.venv/bin/python" ]; then
    mkdir -p "$ROOT/.venv"
    python3 -m venv "$(cd "$ROOT/.venv" && pwd -P)"   # the real path: Python 3.13's venv refuses a symlinked .venv (core/tests/runner/root/.venv)
    "$ROOT/.venv/bin/pip" -q install -r "$(cd "$(dirname "$0")" && pwd -P)/../../core/api/requirements.txt" >/dev/null   # the pins live in one file; the real path: shared/checks/check runs this through the symlink core/tests/runner/root/stand
  fi
}

run_one() {
  local id=$(echo "${1%%-*}" | tr 'A-Z' 'a-z') D
  D=$(ls -d "$ROOT"/spikes/"$id"-*/ 2>/dev/null | head -1); D=${D%/}
  [ -n "$D" ] && [ -x "$D/run.sh" ] || { echo "no spike $1"; return 2; }
  local S=$(echo "$id" | tr 'a-z' 'A-Z')
  local CPUS=6 MEM=14g SHM=2g SB=4GB PGARGS="" MAXLIFE=7200 PGIMG=postgres:17.12 SYNC=off  # SYNC=off: the build host's disk cannot show durable-write speed
  [ -f "$D/stand.env" ] && . "$D/stand.env"
  # the major the schema seal is recorded on (shared/checks/gates/seal PG_MAJOR); PGIMAGE picks another server image, PGARGS_EXTRA adds server settings after
  # the stand's own (later -c wins), e.g. production's: PGARGS_EXTRA="-c plan_cache_mode=auto -c jit=on
  # -c random_page_cost=1 -c work_mem=4MB" (synchronous_commit off as the server default is the stand's SYNC=off already)
  [ -n "${PGIMAGE:-}" ] && PGIMG=$PGIMAGE; PGARGS="$PGARGS ${PGARGS_EXTRA:-}"
  local C=$LABEL-$(echo "$S" | tr 'A-Z' 'a-z')-$$
  docker run -d --rm --name "$C" --label stand=$LABEL --cpus "$CPUS" --memory "$MEM" --memory-swap "$MEM" \
    --shm-size "$SHM" -e POSTGRES_USER=spike -e POSTGRES_PASSWORD=spike -p 127.0.0.1::5432 "$PGIMG" \
    -c shared_buffers="$SB" -c work_mem=16MB -c maintenance_work_mem=1GB -c max_connections=300 \
    -c max_wal_size=8GB -c checkpoint_timeout=20min -c random_page_cost=1.1 -c track_io_timing=on \
    -c max_parallel_workers_per_gather=2 -c synchronous_commit=${SYNC:-off} \
    -c shared_preload_libraries=pg_stat_statements -c pg_stat_statements.track=all $PGARGS >/dev/null
  # self-destruct: the container dies after MAXLIFE seconds even if this shell is gone
  ( nohup sh -c "sleep $MAXLIFE; docker rm -fv $C" >/dev/null 2>&1 9>&- & )   # 9>&-: a caller's lock (go.sh) is not held for MAXLIFE
  [ -n "${KEEP:-}" ] || trap "docker rm -fv $C >/dev/null 2>&1 || true" EXIT INT TERM
  # ready = two good answers 2 s apart: the image's first-boot server answers once and then shuts down
  local i ok=0; for i in $(seq 1 600); do
    if docker exec "$C" psql -h 127.0.0.1 -U spike -qtc 'select 1' >/dev/null 2>&1; then ok=$((ok+1)); [ $ok -ge 2 ] && break; sleep 2
    else ok=0; sleep 1; fi
  done; [ $ok -ge 2 ] || { echo "$S ERROR: the stand's Postgres did not answer in time"; return 1; }
  export PGHOST=127.0.0.1 PGPORT=$(docker port "$C" 5432 | head -1 | sed 's/.*://') PGUSER=spike PGPASSWORD=spike PGDATABASE=spike
  export STAND_CONTAINER=$C PSQL="docker exec -i $C psql -U spike -q -v ON_ERROR_STOP=1" PY=$ROOT/.venv/bin/python
  export LIB=$ROOT/stand RESULTS=$ROOT/results PYTHONPATH=$ROOT/stand SPIKE=$S FIXTURE=$ROOT/stand/fixture.sh
  rm -f "$ROOT/results/fixtures-$S.txt"
  export STAND_LIMITS="cpus=$CPUS mem=$MEM shared_buffers=$SB synchronous_commit=$SYNC image=$PGIMG host=build"
  local rc=0
  ( cd "$D" && ./run.sh ) > >(tee "$ROOT/results/$S.log") 2>&1 || rc=$?
  if [ -n "${KEEP:-}" ]; then echo "KEEP: container $C left up on port $PGPORT (dies by itself after ${MAXLIFE}s)"
  else docker rm -fv "$C" >/dev/null 2>&1 || true; fi
  trap - EXIT INT TERM
  if [ -f "$ROOT/results/$S.json" ]; then
    cp "$ROOT/results/$S.json" "$D/result.json"   # the evidence travels with the spike
    "$ROOT/.venv/bin/python" -c "import json,sys; r=json.load(open('$ROOT/results/$S.json')); print('$S', 'PASS' if r.get('pass') is True else ('NUMBER' if r.get('pass') is None else 'FAIL'), '-', r.get('headline',''))"
  else echo "$S ERROR no result file (rc=$rc)"; fi
  return $rc
}

case "${1:-}" in
  run) venv; shift; for s in "$@"; do run_one "$s"; done ;;
  all) venv; for d in "$ROOT"/spikes/*/; do run_one "$(basename "$d")" || true; done ;;
  clean) docker ps -aq --filter label=stand=$LABEL | xargs -r docker rm -fv ;;
  ls) for d in "$ROOT"/spikes/*/; do s=$(basename "$d"); s=$(echo "${s%%-*}" | tr 'a-z' 'A-Z'); f=$ROOT/results/$s.json
        if [ -f "$f" ]; then python3 -c "import json; r=json.load(open('$f')); print('$s', {True:'PASS',False:'FAIL',None:'NUMBER'}[r.get('pass')], r.get('at',''), '-', r.get('headline',''))"; else echo "$s not run"; fi; done ;;
  *) sed -n 2,11p "$0" ;;
esac

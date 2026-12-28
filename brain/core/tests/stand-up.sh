#!/bin/bash
# core/tests/stand-up.sh — a stand on one machine: a database and this API, for the checks that need them.
#   core/tests/stand-up.sh db      a long-lived limited Postgres (container core-state-1120-api, self-destructs after MAXLIFE),
#                                database `brain`: core/sql installed, fixture core-company loaded (its `root` made "all":
#                                the stand-only bootstrap stand-in; a real install names FIRST_OPERATOR_EMAIL instead)
#   core/tests/stand-up.sh api     start brain-api detached (port $API_PORT, default 18640; 127.0.0.1 only), log in $RUN/api.log
#                                + STAND ONLY webapp origin on $WEBAPP_PORT (default 18641): lifted webapp pages unsandboxed, dev mock sign-in cookie
#   core/tests/stand-up.sh seed    land packages/ through brain-api as the operator ($PKG_SEED/load.py), then shared/stand/fixtures/dev-stand/seed.py (people)
#   core/tests/stand-up.sh down    stop the API and remove this container (only this one, by name)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
C=${STAND_C:-core-state-1120-api${STAND_NAME:+-$STAND_NAME}}   # own stand: STAND_C (full name) or STAND_NAME (suffix); set PGPORT, API_PORT, WEBAPP_PORT too
PGPORT=${PGPORT:-18690}
API_PORT=${API_PORT:-18640}
MAXLIFE=${MAXLIFE:-86400}   # 24 h; the container self-deletes after this
PY=$ROOT/.venv/bin/python
KEYDIR=$ROOT/results/api-keys
export PSQL="docker exec -i $C psql -U spike -q -v ON_ERROR_STOP=1"
# GUARD: the shared stand (container core-state-1120-api, ports 18690/18640/18641) is the one people open.
# Nothing may drop, reset, re-create, re-seed or stop it by default: a helper brings up its own stand (STAND_NAME or STAND_C plus
# its own PGPORT, API_PORT, WEBAPP_PORT). Only its keeper, on purpose, passes SHARED_STAND_OK=1.
SHARED=core-state-1120-api
RUN=$ROOT/results; [ "$C" = "$SHARED" ] || RUN=$ROOT/results/$C   # the stand's own pid, log, seed and expiry files (tests: BRAIN_SEED=$RUN/seed.json)
case "${1:-}" in db|seed|down|api)
  if { [ "$C" = "$SHARED" ] || [ "$PGPORT" = 18690 ] || [ "$API_PORT" = 18640 ] || [ "${WEBAPP_PORT:-18641}" = 18641 ]; } && [ "${SHARED_STAND_OK:-}" != 1 ]; then
    echo "refused: '$1' would touch the shared stand ($SHARED, 18690/18640/18641). Use your own STAND_NAME and ports, or SHARED_STAND_OK=1 on purpose." >&2
    exit 64
  fi;;
esac
case "${1:-}" in
  db)
    docker rm -fv $C >/dev/null 2>&1 || true
    id=$(docker run -d --rm --name $C --label stand=core-state-1120 --cpus 2 --memory 2g --memory-swap 2g --shm-size 256m \
      -e POSTGRES_USER=spike -e POSTGRES_PASSWORD=spike -p 127.0.0.1:$PGPORT:5432 ${PGIMAGE:-postgres:16} \
      -c shared_buffers=256MB -c max_connections=100 -c synchronous_commit=off)
    ( nohup sh -c "sleep $MAXLIFE; docker rm -fv $id" >/dev/null 2>&1 & )   # this container only: a later db of the same name stays
    mkdir -p "$RUN"
    echo "stand db $C expires $(date -u -d @$(( $(date +%s) + MAXLIFE )) +%Y-%m-%dT%H:%MZ)" | tee "$RUN/stand-expiry"
    ok=0; for i in $(seq 1 90); do
      if docker exec $C psql -h 127.0.0.1 -U spike -qtc 'select 1' >/dev/null 2>&1; then ok=$((ok+1)); [ $ok -ge 2 ] && break; sleep 2; else ok=0; sleep 1; fi
    done
    $PSQL -c "CREATE DATABASE brain" >/dev/null
    BOOTSTRAP_FIXTURE=1 CORE_APP_PASSWORD=spike "$ROOT/core/install.sh" brain   # STAND ONLY: the fixture brings "all" and its admin
    ( cd "$ROOT/shared/stand/fixtures/core-company" && ./load.sh brain )
    echo "db up: 127.0.0.1:$PGPORT/brain (dies by itself after ${MAXLIFE}s)";;
  api)
    mkdir -p "$KEYDIR"; [ -f "$KEYDIR/signer.key" ] || PYTHONPATH="$ROOT" "$PY" -m core.api.request.caller_tokens keygen "$KEYDIR"
    mkdir -p "$RUN"; [ -f "$RUN/api.pid" ] && kill "$(cat "$RUN/api.pid")" 2>/dev/null || true
    PYTHONPATH="$ROOT" BRAIN_DSN="host=127.0.0.1 port=$PGPORT dbname=brain user=core_app password=spike" BRAIN_PUBKEY=$KEYDIR/signer.pub \
    BRAIN_SIGNER_KEY=$KEYDIR/signer.key DEV_MOCK_SIGNIN=1 API_PORT=$API_PORT WEBAPP_PORT=${WEBAPP_PORT:-18641} \
      setsid nohup "$PY" -m core.api.server.app > "$RUN/api.log" 2>&1 < /dev/null &
    echo $! > "$RUN/api.pid"; sleep 1; curl -s "http://127.0.0.1:$API_PORT/v1/health"; echo;;
  seed)
    BRAIN_API=http://127.0.0.1:$API_PORT BRAIN_SIGNER_KEY=$KEYDIR/signer.key "$PY" "${PKG_SEED:?set PKG_SEED}/load.py" --out "$RUN/seed.json"
    BRAIN_API=http://127.0.0.1:$API_PORT BRAIN_SIGNER_KEY=$KEYDIR/signer.key "$PY" "$ROOT/shared/stand/fixtures/dev-stand/seed.py" "$RUN/seed.json";;
  down)
    [ -f "$RUN/api.pid" ] && kill "$(cat "$RUN/api.pid")" 2>/dev/null || true
    docker rm -fv $C >/dev/null 2>&1 || true;;
  *) sed -n 2,9p "$0";;
esac

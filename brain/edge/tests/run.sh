#!/usr/bin/env bash
# Edge alone: the real configuration, two stand-ins behind it, and every request of cases.json.
#
#   ./run.sh           checked with everything switched on, with everything off, and behind a proxy that is named; then each of the three is run and asked
#   ./run.sh --check   only checked: nothing is started
#
# Needs caddy 2.11 and python3. No API, no Broker, no database, no internet.
set -euo pipefail
cd "$(dirname "$0")/.."

scratch=$(mktemp -d)
started=()
# shellcheck disable=SC2329  # called by the trap
stop() { [ ${#started[@]} -eq 0 ] || kill "${started[@]}" 2>/dev/null || true; rm -rf "$scratch"; }
trap stop EXIT

export XDG_DATA_HOME="$scratch" XDG_CONFIG_HOME="$scratch"
export EDGE_HOST=brain.example.test EDGE_CONFIRM_HOST=confirm.example.test EDGE_PAGES_HOST=pages.example.net EDGE_CERTIFICATES=local
export EDGE_CORE=127.0.0.1:18080 EDGE_CORE_WEB=127.0.0.1:18081 EDGE_CORE_CONFIRM=127.0.0.1:18082 EDGE_BROKER=127.0.0.1:18100

check() { caddy validate --adapter caddyfile --config "$1" >"$scratch/check.log" 2>&1 || { cat "$scratch/check.log"; exit 1; }; }

wait_for_port() {
  for _ in $(seq 50); do (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null && return; sleep 0.1; done
  echo "nothing listens on $1"; exit 1
}

# The port opens before the certificate is there: a handshake says that the edge is ready.
wait_for_certificate() {
  wait_for_port "$1"
  python3 - "$1" "$EDGE_HOST" <<'PY' || { echo "no certificate on $1"; exit 1; }
import socket, ssl, sys, time
any_certificate = ssl._create_unverified_context()
for _ in range(100):
    try:
        with socket.create_connection(("127.0.0.1", int(sys.argv[1])), 2) as s, any_certificate.wrap_socket(s, server_hostname=sys.argv[2]):
            sys.exit(0)
    except OSError:
        time.sleep(0.1)
sys.exit(1)
PY
}

check tests/upstreams.caddy
for all in on off; do
  EDGE_CONFIRM=$all EDGE_PUBLISHED=$all EDGE_CONNECTIONS=$all EDGE_PAGES=$all check every-host
done
EDGE_PROXY="127.0.0.1/32 10.0.0.0/8" check every-host
echo "the configuration holds with everything on, with everything off, and behind proxies that are named"
[ "${1:-}" != --check ] || exit 0

caddy run --adapter caddyfile --config tests/upstreams.caddy >"$scratch/upstreams.log" 2>&1 & started+=($!)
wait_for_port 18080

failed=0
for all in on off; do
  log="$scratch/edge-$all.log"
  EDGE_CONFIRM=$all EDGE_PUBLISHED=$all EDGE_CONNECTIONS=$all EDGE_PAGES=$all caddy run --adapter caddyfile --config every-host >"$log" 2>&1 & edge=$!
  started+=("$edge")
  wait_for_certificate 8443
  python3 tests/send.py 8443 8080 "$log" confirm=$all published=$all connections=$all pages=$all proxy=off || failed=1
  kill "$edge"; wait "$edge" 2>/dev/null || true
done

# Once more behind a proxy that is named: the caller is then who the proxy says.
log="$scratch/edge-proxy.log"
EDGE_PROXY=127.0.0.1/32 caddy run --adapter caddyfile --config every-host >"$log" 2>&1 & edge=$!
started+=("$edge")
wait_for_certificate 8443
python3 tests/send.py 8443 8080 "$log" confirm=off published=off connections=on pages=off proxy=on || failed=1
kill "$edge"; wait "$edge" 2>/dev/null || true

# The logs, with Edge writing all it can: the error line of a failed request and the proxy's own lines come only at the level debug.
# Nothing listens on 18099: the second time the API is gone.
cp -R every-host hosts "$scratch/"
sed 's/^\tadmin off$/&\n\tdebug/' every-host >"$scratch/every-host"
for api in 18080 18099; do
  log="$scratch/logs-$api.log"
  EDGE_CORE=127.0.0.1:$api caddy run --adapter caddyfile --config "$scratch/every-host" >"$log" 2>&1 & edge=$!
  started+=("$edge")
  wait_for_certificate 8443
  python3 tests/logs.py 8443 8080 "$log" "$([ "$api" = 18080 ] && echo 200 || echo 503)" || failed=1
  kill "$edge"; wait "$edge" 2>/dev/null || true
done
exit $failed

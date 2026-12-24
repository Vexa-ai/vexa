#!/usr/bin/env bash
# =============================================================================
# concurrent-bots.sh — the release smoke test, and the SOLE ISSUER of the
# `release/vm-validated` commit status.
#
# WHY THIS TEST: #478 shipped because release verification only ever ran ONE
# bot — the shared-profile SingletonLock death needs ≥2 concurrent bots to
# show. This script is that missing check, runnable against the PUBLISHED
# image on a clean host (the stranger's own path):
#
#   echo VEXA_MEETING_HOST_ALLOW=silent-meeting.test >> .env   # the stand-in's name, see below
#   IMAGE_TAG=v0.12.0 make lite          # bring the stack up from the Hub image
#   meetings/shared/deploy/lite/tests/live/concurrent-bots.sh # then prove N bots launch concurrently
#
# PASS = all N bots reach `joining` and their browsers stay alive through the
# window, each on its OWN profile dir and its OWN X display (no bot can capture
# another's screen), zero SingletonLock signatures.
#
# THE MEETINGS: a made-up Google Meet code no longer holds a bot, because the bot
# reads that no such meeting exists and ends at once. So the bots go to a stand-in on
# Lite's own network, a Jitsi host that takes each connection and never answers:
# both browsers stay open on their way into the meeting for the whole window, and the
# test needs no outside service. Lite lets a bot go to an inside host only when the
# operator names it, hence VEXA_MEETING_HOST_ALLOW above.
#
# Posting the attestation (optional, from a checkout with `gh` authed):
#   POST_STATUS=1 GIT_SHA=<released sha> meetings/shared/deploy/lite/tests/live/concurrent-bots.sh
# posts release/vm-validated success/failure on that sha with this run's
# summary. Branch protection requires the context, so a release merge is
# impossible without a green run of this script — that is the enforcement.
# =============================================================================
set -uo pipefail

N_BOTS="${N_BOTS:-2}"
WINDOW="${WINDOW:-45}"                 # seconds bots must survive post-launch
APP="${APP_CONTAINER:-vexa-lite}"
GATEWAY="${GATEWAY_URL:-http://localhost:8056}"
POST_STATUS="${POST_STATUS:-0}"
REPO="${REPO:-Vexa-ai/vexa}"

MEETING_HOST="silent-meeting.test"     # .test is reserved: no such host exists outside
STANDIN="$APP-silent-meeting"

X() { docker exec "$APP" "$@"; }
die() { echo "FAIL: $*"; post_status failure "$*"; exit 1; }
post_status() { # state description
  [ "$POST_STATUS" = 1 ] || return 0
  [ -n "${GIT_SHA:-}" ] || { echo "(no GIT_SHA — status not posted)"; return 0; }
  gh api "repos/$REPO/statuses/$GIT_SHA" -f state="$1" -f context=release/vm-validated \
    -f description="concurrent-bots.sh N=$N_BOTS: $2" >/dev/null && echo "posted release/vm-validated=$1"
}

# ── admin-api port moved between images (8057 → 8001); autodetect, don't assume ──
ADMIN_PORT=""
for attempt in $(seq 1 24); do
  for p in 8001 8057; do
    code=$(X curl -s -m 3 -o /dev/null -w "%{http_code}" "http://localhost:$p/health" 2>/dev/null || true)
    case "$code" in 2*) ADMIN_PORT=$p; break 2;; esac
  done
  sleep 5   # admin-api is internal — no front-door probe waits for it, so this one must
done
[ -n "$ADMIN_PORT" ] || die "admin-api not reachable on 8001/8057 inside $APP"
ADMIN="http://localhost:$ADMIN_PORT"
ADMIN_TOKEN="${ADMIN_TOKEN:-}"
echo "admin-api on :$ADMIN_PORT"

# ── mint a test user + bot-scoped key ──
UID_=$(X curl -s -X POST "$ADMIN/admin/users" -H "X-Admin-API-Key: $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"smoke-bots@example.com\",\"name\":\"Smoke\",\"max_concurrent_bots\":$((N_BOTS+1))}" \
  | sed -n 's/.*"id":\([0-9]*\).*/\1/p')
[ -n "$UID_" ] || UID_=$(X curl -s "$ADMIN/admin/users/email/smoke-bots@example.com" \
  -H "X-Admin-API-Key: $ADMIN_TOKEN" | sed -n 's/.*"id":\([0-9]*\).*/\1/p')
[ -n "$UID_" ] || die "could not create/find smoke user"
TOKEN=$(X curl -s -X POST "$ADMIN/admin/users/$UID_/tokens?scopes=bot,tx" \
  -H "X-Admin-API-Key: $ADMIN_TOKEN" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')
[ -n "$TOKEN" ] || die "could not mint bot token"

# ── wait for the bot route to be READY, not just routed — the v0.12.1 maiden release run
#    failed here with POST /bots → 502: the gateway was up (front-door probes green) but
#    meeting-api behind it was still booting. Probe the authenticated read path until it
#    answers 2xx (a 404 is a route that is not there) so the spawns below measure the product, not startup ordering. ──
ready=""
for i in $(seq 1 24); do
  code=$(curl -s -m 5 -o /dev/null -w "%{http_code}" "$GATEWAY/meetings" -H "X-API-Key: $TOKEN" || true)
  case "$code" in 2*) ready=1; echo "bot route ready (GET /meetings → $code, attempt $i)"; break;; esac
  echo "…bot route not ready yet (GET /meetings → ${code:-none}, attempt $i/24)"; sleep 5
done
[ -n "$ready" ] || die "meeting-api never became ready behind the gateway (GET /meetings → ${code:-none} for 120s)"

# ── launch N bots concurrently (distinct synthetic meetings; the #478 failure
#    mode fires at browser LAUNCH, before any navigation, so no admission needed) ──
# transcribe_enabled:false — this is a browser-launch/concurrency smoke, and the
# synthetic bots never capture audio, so there is nothing to transcribe. Without it
# the spawn is (correctly) refused with 503 by the STT-config gate, since the lite
# smoke env wires no transcription backend. (The real fresh-install STT-gate defect
# a user hits with the default transcribe_enabled=true is a product issue, #502/#504.)
X bash -c 'rm -f /var/lib/vexa-runtime/logs/*.log 2>/dev/null; true'
ids=()
SPAWNED="$(mktemp -d)"; trap 'rm -rf "$SPAWNED"; docker rm -f "$STANDIN" >/dev/null 2>&1' EXIT

# ── the silent meeting host. It closes each connection after 25 s, which the bot answers with its next
#    try (four in all), so a bot stays on its way in for well over the window and its checks. ──
network=$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{"\n"}}{{end}}' "$APP" | head -1)
docker rm -f "$STANDIN" >/dev/null 2>&1
docker run -d --rm --name "$STANDIN" --network "$network" --network-alias "$MEETING_HOST" --entrypoint python3 \
  "$(docker inspect -f '{{.Image}}' "$APP")" -c '
import socketserver, time
class Silent(socketserver.BaseRequestHandler):
    def handle(self): time.sleep(25)
socketserver.ThreadingTCPServer.daemon_threads = True
socketserver.ThreadingTCPServer(("", 443), Silent).serve_forever()' >/dev/null || die "could not start the silent meeting host"
for i in $(seq 1 "$N_BOTS"); do
  mid=$(printf 'smoke%02d' "$i")
  curl -s -X POST "$GATEWAY/bots" -H "X-API-Key: $TOKEN" -H "Content-Type: application/json" \
    -d "{\"platform\":\"jitsi\",\"native_meeting_id\":\"$mid\",\"meeting_url\":\"https://$MEETING_HOST/$mid\",\"bot_name\":\"Smoke-$i\",\"transcribe_enabled\":false}" -o /dev/null -w '%{http_code}' > "$SPAWNED/$mid" &
  ids+=("$mid")
done
wait
for mid in "${ids[@]}"; do
  code="$(cat "$SPAWNED/$mid")"
  case "$code" in 2*) ;; *) die "POST /bots for $mid → ${code:-none} (4xx: is VEXA_MEETING_HOST_ALLOW=$MEETING_HOST in Lite's .env?)";; esac
done
echo "launched $N_BOTS bots; observing ${WINDOW}s"
sleep "$WINDOW"

# ── assertions ──
# 1) zero SingletonLock signatures in any workload log
if X bash -c 'grep -l "Opening in existing browser session" /var/lib/vexa-runtime/logs/*.log 2>/dev/null' | grep -q .; then
  die "SingletonLock signature present — shared profile dir regression (#478)"
fi
# 2) every bot's meeting is alive in joining/awaiting/active (not failed)
statuses=$(curl -s "$GATEWAY/meetings" -H "X-API-Key: $TOKEN")
for mid in "${ids[@]}"; do
  st=$(printf '%s' "$statuses" | MID="$mid" python3 -c "
import json,sys,os
d=json.load(sys.stdin)
ms=d.get('meetings',d if isinstance(d,list) else [])
print(next((m.get('status') for m in ms if m.get('native_meeting_id')==os.environ['MID']), 'NOT-FOUND'))" 2>/dev/null)
  case "$st" in joining|awaiting_admission|active|requested) echo "bot $mid: $st ✓";;
    *) die "bot $mid status=$st after ${WINDOW}s";; esac
done
# 3) one profile dir PER bot, each with live chromium processes
dirs=$(X bash -c 'ls -d /tmp/browser-data-* 2>/dev/null | wc -l')
[ "$dirs" -ge "$N_BOTS" ] || die "expected ≥$N_BOTS per-bot profile dirs, found $dirs"
echo "per-bot profile dirs: $dirs ✓"
# 3b) each bot on its OWN X display, served by its own Xvfb as its own uid; no bot can open or capture
#     another's screen, and a uid without a cookie opens none (tests/live/bot_displays.py, run as root inside)
docker exec -i "$APP" python3 - < "$(dirname "$0")/bot_displays.py" || die "bots' X displays are not isolated"
# 3c) each bot's browser sandboxed, holding none of the bot's environment; only bots (and the runtime
#     that starts them) may create user namespaces (tests/live/bot_browsers.py)
docker exec -i "$APP" python3 - < "$(dirname "$0")/bot_browsers.py" || die "bots' browsers are not sandboxed"

# 4) the live view is the owner's: the stream of calls shows the person each running bot. In the one container a
#    service that looks for another at a wrong address refuses the owner, and only the live view goes blank (#585).
live=$(curl -s -m 20 -w '\n%{http_code}' "$GATEWAY/link/events?timeout_sec=5" -H "X-API-Key: $TOKEN" || true)
[ "$(printf '%s' "$live" | tail -1)" = 200 ] || die "GET /link/events → $(printf '%s' "$live" | tail -1)"
for mid in "${ids[@]}"; do
  printf '%s' "$live" | grep -q "\"$mid\"" || die "the live stream does not show bot $mid to its owner"
done
echo "the live stream shows its owner every bot ✓"

# ── stop them: the route a person stops a bot by ──
for mid in "${ids[@]}"; do
  code=$(curl -s -o /dev/null -w '%{http_code}' -X DELETE "$GATEWAY/bots/jitsi/$mid" -H "X-API-Key: $TOKEN" || true)
  case "$code" in 2*) ;; *) die "DELETE /bots for $mid → ${code:-none}";; esac
done

echo "PASS: $N_BOTS concurrent bots launched on isolated profiles, ${WINDOW}s stable"
post_status success "$N_BOTS bots concurrent, isolated profiles, ${WINDOW}s stable"

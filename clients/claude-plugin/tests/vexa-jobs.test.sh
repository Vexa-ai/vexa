#!/bin/sh
# Path B, «routed live»: the Brain connector sign-in (bin/vexa-brain-login) and the job line (vexa-link --jobs), against a
# fake Brain. Checks: the sign-in keeps only a refresh token (0600); the job loop is its own process (jobs.pid) and asks
# at most every VEXA_JOBS_EVERY s; a waiting job reaches events.jsonl once, addressed to the chat holding its role, and
# only with the job's own fields; a role nobody holds gets nothing; a role taken over by another chat is sent to it;
# used/, owner, pinned, offset and the meeting line's files are never touched; a Brain without waiting_agent_jobs is
# asked through find; a refused refresh ends the line as signed-out. Run: sh tests/vexa-jobs.test.sh
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d); srv=""; trap 'kill $srv 2>/dev/null; rm -rf "$work"' EXIT
cat > "$work/brain.py" <<'PY'
import http.server, json, sys, urllib.parse
port, log, mode = int(sys.argv[1]), open(sys.argv[2], "a"), sys.argv[3]
J1, J2, J3 = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
JOBS = {J1: {"kind": "AgentJob", "title": "Answer the founder\nin the inbox", "role": "obj-flywheel-framework", "stage": "waiting"},
        J2: {"kind": "AgentJob", "title": "Sales follow-up", "role": "sales", "stage": "waiting"},
        J3: {"kind": "Task", "title": "Not a job", "role": "obj-flywheel-framework", "stage": "waiting"}}
REVF = sys.argv[2] + ".rev"     # the test writes J1's rev here (a release back to waiting is a new rev)
def rev(i):
    try: return int(open(REVF).read()) if i == J1 else 2
    except Exception: return 2
n = {"rt": 0}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, code, obj, hdr=()):
        b = json.dumps(obj).encode(); self.send_response(code)
        for k, v in hdr: self.send_header(k, v)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/api/oauth/authorize":   # the person signed in: the code goes to the loopback redirect
            assert q["code_challenge_method"] == "S256" and q["resource"].endswith("/mcp"), q
            self.send_response(302); self.send_header("Location", q["redirect_uri"] + "?code=c0de.x&state=" + q["state"]); self.end_headers(); return
        self.out(404, {})
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if self.path == "/api/oauth/register":
            d = json.loads(body); return self.out(201, {"client_id": "cid." + str(len(d["redirect_uris"][0])), "redirect_uris": d["redirect_uris"]})
        if self.path == "/api/oauth/token":
            f = dict(urllib.parse.parse_qsl(body))
            log.write("token %s\n" % f["grant_type"]); log.flush()
            if mode == "refuse" and f["grant_type"] == "refresh_token": return self.out(400, {"error": "invalid_grant"})
            if f["grant_type"] == "authorization_code" and not f.get("code_verifier"): return self.out(400, {"error": "invalid_grant"})
            n["rt"] += 1
            return self.out(200, {"access_token": "vxa.at%d" % n["rt"], "refresh_token": ("vxr.rt%d" if f["grant_type"] == "authorization_code" else "vxr.rf%d") % n["rt"], "expires_in": 3600})
        if self.path == "/mcp":
            if self.headers.get("Authorization", "")[:11] != "Bearer vxa.": return self.out(401, {})
            m = json.loads(body); name, a = m["params"]["name"], m["params"]["arguments"]
            log.write("call %s %s\n" % (name, json.dumps(a, sort_keys=True))); log.flush()
            def res(o, err=False): return self.out(200, {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(o)}], "structuredContent": o, "isError": err}})
            if name == "waiting_agent_jobs":
                if mode == "nofind": return res({"status": 404, "error": "no such tool"}, True)
                return res({"results": [{"id": i, "kind": "AgentJob", "rev": rev(i), "body": json.dumps(j)[:200]} for i, j in JOBS.items() if j["role"] in a["roles"]]})
            if name == "find":
                roles = a["where"]["all"][1]["value"]
                return res({"results": [{"id": i, "kind": "AgentJob", "rev": rev(i)} for i, j in JOBS.items() if j["role"] in roles]})
            if name == "get_nodes":
                return res({"nodes": [{"id": i, "rev": rev(i), "body": json.dumps({k: JOBS[i][k] for k in ("kind", "title", "role", "stage")})} for i in a["ids"].split(",") if i in JOBS], "missing": []})
        self.out(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY
fail=0
ok() { echo "ok   $1"; }
no() { echo "FAIL $1"; fail=1; }
port=$((20000 + $$ % 20000))
start() { : > "$work/log"; python3 "$work/brain.py" $port "$work/log" "$1" & srv=$!; sleep 0.5; }
J1=11111111-1111-4111-8111-111111111111
A=aaaaaaaa-0000-4000-8000-00000000000a; B=bbbbbbbb-0000-4000-8000-00000000000b

# 1. sign-in: the code reaches the loopback port, the credential keeps the refresh token only
export HOME="$work/home"; mkdir -p "$HOME"
start ok
VEXA_LOGIN_NO_OPEN=1 VEXA_LOGIN_SECONDS=20 VEXA_LOGIN_PORT=$((port + 1)) sh "$here/bin/vexa-brain-login" "http://127.0.0.1:$port" > "$work/login" 2>&1 &
lp=$!; sleep 1
url=$(sed -n 's/^open //p' "$work/login")
curl -sS -L -o "$work/page" "$url" 2>/dev/null; wait $lp
[ "$(tail -n 1 "$work/login")" = signed-in ] && ok "sign-in: signed-in" || no "sign-in: $(cat "$work/login")"
C="$HOME/.vexa/brain/credentials.json"
jq -e '.refresh_token == "vxr.rt1" and .brain != null and .client_id != null and (has("access_token") | not)' "$C" >/dev/null 2>&1 \
  && ok "the credential holds the refresh token, no access token" || no "credential: $(cat "$C" 2>/dev/null)"
[ "$(stat -f %Lp "$C" 2>/dev/null || stat -c %a "$C")" = 600 ] && ok "the credential is 0600" || no "credential mode"
grep -q Connected "$work/page" && ok "the browser is told it is connected" || no "page"
kill $srv; wait $srv 2>/dev/null

# 2. the job line: two chats, one role each; the job goes to the holder of its role only, once
L="$HOME/.vexa/link"; mkdir -p "$L/roles" "$L/used"
now=$(($(date +%s) * 1000))
printf '{"session":"%s","at_ms":1,"seen":%s}' $A $now > "$L/roles/obj-flywheel-framework.json"
printf '{"session":"%s","at_ms":2,"seen":%s}' $B $now > "$L/roles/fw-desk.json"
echo 5 > "$L/used/$B"; echo "$B" > "$L/owner"; echo 0 > "$L/offset"
snap() { (cd "$L" && ls -l used owner offset 2>/dev/null; cat owner offset; ls link.pid state.json 2>/dev/null); }
before=$(snap)
start ok
VEXA_JOBS_EVERY=1 sh "$here/bin/vexa-link" --jobs > "$work/jobs" 2>&1 & jp=$!
sleep 4
[ "$(cat "$L/jobs.pid" 2>/dev/null)" = "$jp" ] && ok "its own pid file (jobs.pid)" || no "jobs.pid"
VEXA_JOBS_EVERY=1 sh "$here/bin/vexa-link" --jobs > "$work/second" 2>&1
case "$(cat "$work/second")" in "running $jp") ok "a second start yields" ;; *) no "second: $(cat "$work/second")" ;; esac
lines=$(grep -c '"type":"job"' "$L/jobs.jsonl" 2>/dev/null)
[ "$lines" = 1 ] && ok "one job line after several polls" || no "job lines: $lines"
jq -e --arg a $A --arg j $J1 'select(.type == "job") | .chat == $a and .job == $j and .role == "obj-flywheel-framework" and .rev == 2
  and .title == "Answer the founder in the inbox" and (keys - ["chat","job","rev","role","title","ts","type"] == [])' "$L/jobs.jsonl" >/dev/null \
  && ok "addressed to chat A (the holder of the job's role), the job's fields only" || no "line: $(cat "$L/jobs.jsonl")"
grep -q "$B" "$L/jobs.jsonl" && no "chat B got a line" || ok "chat B (fw-desk) gets nothing"
grep -q sales "$L/jobs.jsonl" && no "the unheld role's job went out" || ok "a job for a role nobody holds stays out"
polls=$(grep -c 'call waiting_agent_jobs' "$work/log"); [ "$polls" -ge 2 ] && [ "$polls" -le 5 ] && ok "asked every second here ($polls in 4 s)" || no "polls: $polls"
grep -q '"roles": \["fw-desk", "obj-flywheel-framework"\]' "$work/log" && ok "asks for exactly the held roles" || no "roles: $(grep waiting "$work/log" | head -1)"
[ "$(grep -c 'call get_nodes' "$work/log")" = 1 ] && ok "reads a job once" || no "get_nodes: $(grep -c get_nodes "$work/log")"
grep -q '"state":"running"' "$L/jobs-state.json" && ok "jobs-state running" || no "state: $(cat "$L/jobs-state.json")"
# the role moves to chat B: the job goes to B
printf '{"session":"%s","at_ms":3,"seen":%s}' $B $(($(date +%s) * 1000)) > "$L/roles/obj-flywheel-framework.json"
sleep 3
[ "$(grep -c "\"chat\":\"$B\"" "$L/jobs.jsonl")" = 1 ] && ok "a role taken over: the new holder gets the job once" || no "takeover: $(cat "$L/jobs.jsonl")"
echo 5 > "$work/log.rev"; sleep 3
[ "$(grep -c '"rev":5' "$L/jobs.jsonl")" = 1 ] && ok "a new rev (released back to waiting) is sent again, once" || no "rev: $(cat "$L/jobs.jsonl")"
touch "$L/jobs.stop"; sleep 2; kill $jp 2>/dev/null; wait $jp 2>/dev/null
[ "$(snap)" = "$before" ] && ok "used/, owner, offset untouched; no meeting line started" || no "touched: $(snap)"
[ -e "$L/events.jsonl" ] && no "the job line wrote the meeting spool" || ok "the meeting spool (events.jsonl) is not written"
[ "$(head -n 1 "$L/jobs.jsonl" | jq -r .type)" = jobs-file ] && ok "jobs.jsonl starts with its file id" || no "header: $(head -n 1 "$L/jobs.jsonl")"
grep -q 33333333 "$L/jobs.jsonl" && no "a node that is not an AgentJob went out" || ok "only AgentJob nodes go out"
grep -q 'vxr.rt' "$work/jobs" && no "a token was printed" || ok "no token printed"
[ "$(jq -r .refresh_token "$C")" != vxr.rt1 ] && ok "the newer refresh token is written back" || no "rt not rotated"
kill $srv; wait $srv 2>/dev/null

# 3. a Brain without waiting_agent_jobs: asked through find; a full jobs.jsonl is rotated by its one writer
rm -f "$L/jobs.stop" "$work/log.rev"
first_id=$(head -n 1 "$L/jobs.jsonl" | jq -r .id)
start nofind
VEXA_JOBS_MAX=10 VEXA_JOBS_EVERY=1 sh "$here/bin/vexa-link" --jobs > /dev/null 2>&1 & jp=$!
sleep 3; touch "$L/jobs.stop"; sleep 2; kill $jp 2>/dev/null; wait $jp 2>/dev/null
grep -q 'call find' "$work/log" && [ "$(grep -c '"type":"job"' "$L/jobs.jsonl")" = 1 ] && ok "falls back to find" || no "find fallback: $(cat "$L/jobs.jsonl" 2>/dev/null)"
[ "$(head -n 1 "$L/jobs.jsonl.old" | jq -r .id)" = "$first_id" ] && [ "$(head -n 1 "$L/jobs.jsonl" | jq -r .id)" != "$first_id" ] \
  && ok "rotated: the old file kept whole as jobs.jsonl.old, a new id begins jobs.jsonl" || no "rotation"
kill $srv; wait $srv 2>/dev/null

# 4. the refresh refused: signed-out, exit 2
rm -f "$L/jobs.stop"
start refuse
VEXA_JOBS_EVERY=1 sh "$here/bin/vexa-link" --jobs > "$work/out" 2>&1; code=$?
[ "$code" = 2 ] && [ "$(tail -n 1 "$work/out")" = signed-out ] && ok "refused refresh: signed-out (exit 2)" || no "refuse: $code $(cat "$work/out")"
[ -f "$L/jobs.pid" ] && no "jobs.pid left behind" || ok "no pid left behind"
exit $fail

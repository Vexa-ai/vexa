"""Brain-api's counters page and request logs (core/api/server/counters.py), against a seeded stand.
  BRAIN_API=... BRAIN_SIGNER_KEY=... BRAIN_SEED=seed.json python core/tests/api/server/test_counters.py [--secrets <file>]   # page + counts
  python core/tests/api/server/test_counters.py --logs <api log> --secrets <file>                                           # the log lines
The first run writes the token and the marker it sent to --secrets; the second asserts none of them reached the log."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, re, socket, struct, sys, time, uuid

C = client.Checks()
a = sys.argv[1:]
SECRETS = a[a.index("--secrets") + 1] if "--secrets" in a else None

if "--logs" in a:
    sec = json.load(open(SECRETS))
    txt = open(a[a.index("--logs") + 1]).read()
    lines = [l for l in txt.splitlines() if l.startswith("{") and '"rid"' in l]
    rows = [json.loads(l) for l in lines]
    C.add("the API wrote one JSON line per call (>= the calls obs_test made: %d)" % sec["calls"], len(rows) >= sec["calls"], len(rows))
    got = [json.loads(l) for l in lines]
    K = {"t", "call", "status", "ms", "rid", "db_ms", "tx"}   # db_ms, tx: the call's database time and transactions
    def shape(r):   # an MCP call's line also names its tool (core/api/server/counters.py record: the tool's name, never its arguments)
        return set(r) == K or (r.get("call") == "mcp" and set(r) == K | {"tool"} and isinstance(r["tool"], str))
    C.add("every log line has exactly t, call, status, ms, rid, db_ms, tx (and an MCP call's tool)", all(shape(r) for r in rows), [r for r in rows if not shape(r)][:2])
    C.add("db_ms and tx are numbers, db_ms at most ms", all(isinstance(r["db_ms"], (int, float)) and isinstance(r["tx"], int) and 0 <= r["db_ms"] <= r["ms"] + 0.2
                                                       for r in got), [r for r in got if not (0 <= r["db_ms"] <= r["ms"] + 0.2)][:2])
    wt = [r["tx"] for r in got if r["call"] == "whoami" and r["status"] == 200]
    C.add("a signed whoami runs 2 transactions at the fewest: the caller's erase receipt and end in one, then the read (was 3)",
          bool(wt) and min(wt) == 2, sorted(set(wt)))
    for k in ("token", "marker", "node", "operator", "member"):
        C.add("no log line carries the %s obs_test sent" % k, sec[k] not in txt)
    C.add("no log line carries a path or query (no '/v1/' and no '?')", not any("/v1/" in l or "?" in l for l in lines))
    C.done("obs-logs")

S = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))
OP = keys.fid(1); MEMBER = S["people"][0]["id"]; STRANGER = str(uuid.uuid4())
top, tmem, tstr = client.token(OP), client.token(MEMBER), client.token(STRANGER)
n = 0
def c(*x, **k):
    global n; n += 1; return client.call(*x, **k)

C.add("no token: /ops/counters is 404", c("GET", "/ops/counters")[0] == 404)
C.add("a stranger (signed, not a node): 404", c("GET", "/ops/counters", tok=tstr)[0] == 404)
st, b = c("GET", "/ops/counters", tok=tmem)
C.add("a member who is not the operator: 404, the same body as a missing path", st == 404 and b == c("GET", "/no/such", tok=tmem)[1], (st, b))
st, d0 = c("GET", "/ops/counters", tok=top)
C.add("the operator: 200 with calls, state_db, gate_top", st == 200 and {"calls", "state_db", "gate_top"} <= set(d0), (st, str(d0)[:120]))

def get(d, name, k): return (d["calls"].get(name) or {}).get(k, 0)
for _ in range(7): c("GET", "/v1/whoami", tok=tmem)
for _ in range(3): c("GET", "/v1/count?node=not-a-uuid", tok=tmem)
st, d1 = c("GET", "/ops/counters", tok=top)
C.add("whoami requests moved by exactly 7", get(d1, "whoami", "requests") - get(d0, "whoami", "requests") == 7,
      (get(d0, "whoami", "requests"), get(d1, "whoami", "requests")))
C.add("count requests and 4xx moved by exactly 3, 5xx by 0", get(d1, "count", "requests") - get(d0, "count", "requests") == 3
      and get(d1, "count", "4xx") - get(d0, "count", "4xx") == 3 and get(d1, "count", "5xx") == get(d0, "count", "5xx"))
C.add("ops counters counted its own reads (3 operator reads before this one, 1 member's 404)",
      get(d1, "ops counters", "requests") - get(d0, "ops counters", "requests") == 1 and get(d1, "ops counters", "4xx") >= 3)
w = d1["calls"]["whoami"]
C.add("whoami has p50 and p95 bounds and a histogram summing to its requests", w["p50_ms_le"] is not None and w["p95_ms_le"] is not None
      and sum(w["hist"].values()) == w["requests"], w)
db = d1["state_db"]
C.add("state db: cache hit ratio in (0, 1] and a size in bytes", db["cache_hit_ratio"] and 0 < db["cache_hit_ratio"] <= 1 and db["size_bytes"] > 0, db)
C.add("state db: memory shown as missing when BRAIN_PG_MEMORY is unset, or a ratio when set",
      (db["memory_bytes"] is None and db["memory_missing"]) or (db["memory_bytes"] and db["size_over_memory"] is not None), db)

# the gate: a node with a limit, then 5 usage facts (4 accepted, 1 refused over the limit): 5 checks on that account
marker = "obs-marker-" + uuid.uuid4().hex
st, r = c("POST", "/v1/node", {"body": {"kind": "Note", "title": marker}}, tok=tmem)
node = r.get("id")
c("POST", "/v1/link", {"src": OP, "dst": node, "kind": "change"}, tok=tmem)      # step 15: a limit is the operator's to write
c("POST", "/v1/fact", {"node": node, "body": {"meter": "obs", "limit": 4}, "source": "obs_test"}, tok=top)
codes = [c("POST", "/v1/fact", {"node": node, "body": {"meter": "obs", "use": 1, "note": marker}, "source": "obs_test"}, tok=tmem)[0] for _ in range(5)]
C.add("the gate took 4 and refused the 5th (429)", codes == [201] * 4 + [429], codes)
st, d2 = c("GET", "/ops/counters", tok=top)
g = {x["account"]: x for x in d2["gate_top"]}
C.add("gate checks per second: the account shows exactly 5 checks in the window", node in g and g[node]["checks"] == 5, d2["gate_top"])
C.add("add fact: 4xx moved by 1 (the refused check)", get(d2, "add fact", "4xx") - get(d1, "add fact", "4xx") == 1)
for p in ("/healthz", "/readyz"): c("GET", p)
st, d3 = c("GET", "/ops/counters", tok=top)
C.add("/healthz and /readyz count as «health» (+2), not «web»", get(d3, "health", "requests") - get(d2, "health", "requests") == 2
      and get(d3, "web", "requests") == get(d2, "web", "requests"), (d2["calls"].get("health"), d3["calls"].get("health")))
# a client that leaves mid-request: a long-poll stream, the socket reset before the answer -> "dropped", in neither error class
host, port = client.API.split("//")[1].split(":"); port = int(port.split("/")[0])
k = socket.create_connection((host, port)); k.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); n += 1
k.sendall(("GET /v1/stream?wait=2&nodes=%s HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer %s\r\n\r\n" % (node, tmem)).encode())
time.sleep(0.5); k.close(); time.sleep(3)
st, d4 = c("GET", "/ops/counters", tok=top)
C.add("a stream whose client left: dropped +1, 4xx and 5xx unchanged", get(d4, "stream", "dropped") - get(d3, "stream", "dropped") == 1
      and get(d4, "stream", "4xx") == get(d3, "stream", "4xx") and get(d4, "stream", "5xx") == get(d3, "stream", "5xx"), d4["calls"].get("stream"))
st, h = client.call("GET", "/ops/counters", tok=top, headers={"Accept": "text/html"}, raw=True); n += 1
C.add("the html form names every call counted and the gate's account", st == 200 and "<table id=calls>" in h and "whoami" in h and node in h)
C.add("the html form shows Dropped, and pod and since only: no «limits» sentence", "<th>Dropped</th>" in h and "reset on restart" not in h and "per pod" not in h)
# every answer of this origin names its own server time (Server-Timing app;dur, nothing else), and a served file fetched
# by its own sha256 (?v=) is kept a year; any other v, or none, revalidates as before. After the counts above, so they stay exact.
import hashlib, urllib.request, urllib.error
def head(path, tok=None):
    global n; n += 1
    rq = urllib.request.Request(client.API + path, headers={"Authorization": "Bearer " + tok} if tok else {})
    try:
        with urllib.request.urlopen(rq, timeout=30) as r: return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e: return e.code, e.headers, e.read()
st, hd, _ = head("/v1/whoami", tmem)
stv = hd.get_all("Server-Timing") or []
C.add("an API answer carries exactly one Server-Timing: app;dur=<ms>", st == 200 and len(stv) == 1 and re.fullmatch(r"app;dur=[0-9]+\.[0-9]", stv[0]), stv)
C.add("a refusal carries it too", (head("/v1/whoami")[1].get_all("Server-Timing") or [""])[0].startswith("app;dur="))
# the files the installed Shell declares (web.shell): those its host page (/panel) links, by their bare served path
st, _, page = head("/panel")
files = sorted({u for u in re.findall(r'(?:src|href)="(/[^"?#]+\.(?:js|css|json))(?:\?[^"]*)?"', page.decode("utf-8", "replace") if st == 200 else "")
                if "/_next/static/" not in u})   # /_next/static/ is kept a year already
C.add("the served files include js, css or json to try", bool(files), st)
if files:
    f = files[0]; st, h0, b = head(f); hx = hashlib.sha256(b).hexdigest()
    C.add("a served file with no v: private, no-cache, an ETag", st == 200 and h0.get("Cache-Control") == "private, no-cache" and h0.get("ETag"), (f, st, h0.get("Cache-Control")))
    st, h1, b1 = head(f + "?v=" + hx[:16])
    C.add("?v=<16 hex of its sha256>: the same bytes, public, max-age a year, immutable",
          st == 200 and b1 == b and h1.get_all("Cache-Control") == ["public, max-age=31536000, immutable"], (st, h1.get_all("Cache-Control")))
    C.add("... and keeps its security headers (CSP, nosniff) and its ETag", h1.get("Content-Security-Policy") == h0.get("Content-Security-Policy")
          and h1.get("X-Content-Type-Options") == "nosniff" and h1.get("ETag") == h0.get("ETag"))
    for bad in ("0" * 16, hx[:11], hx[:16].upper(), hx[:16] + "zz"):
        st, h2, b2 = head(f + "?v=" + bad)
        C.add("?v=%s… (not a prefix of its sha256 of 12+ hex): private, no-cache as with no v" % bad[:6], st == 200 and h2.get("Cache-Control") == "private, no-cache" and b2 == b, h2.get("Cache-Control"))
if SECRETS:
    json.dump({"token": tmem, "marker": marker, "node": node, "operator": OP, "member": MEMBER, "calls": n}, open(SECRETS, "w"))
C.done("obs")

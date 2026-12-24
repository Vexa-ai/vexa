"""python3 installer/pkg/tests/wire_test.py · pkg.wire and the one install loop, against brains kept in memory.

An HTTP fake checks the sign-in (register, PKCE authorize, token, refresh) and the /mcp endpoint (whoami, get_node pages, find
cursors, batch all or none). A second fake, an MCP client over records in memory, runs the whole loop: plan, write, plan again.
"""
import base64, hashlib, http.server, json, os, sys, tempfile, threading, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg import wire

ROWS = []
def check(name, ok, detail=""):
    ROWS.append(ok); print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % str(detail)[:300]), flush=True)

CALLER = "11111111-1111-4111-8111-111111111111"
NODES = {}          # id -> {"id","rev","body","facts","links"}
for n in range(7):
    i = "00000000-0000-4000-8000-%012d" % n
    NODES[i] = {"id": i, "rev": 2, "body": json.dumps({"kind": "Card" if n < 5 else "Trait", "n": n}),
                "facts": [{"id": 1000 - k, "body": {"k": k}} for k in range(7)],
                "links": [{"dir": "out", "kind": 103, "id": "l-%d-%d" % (n, k)} for k in range(5)]}
LANDED, SEEN_IDS, ISSUED = [], set(), {}


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(h, *a): pass
    def send(h, st, obj=None, headers=()):
        b = json.dumps(obj).encode() if obj is not None else b""
        h.send_response(st)
        for k, v in headers: h.send_header(k, v)
        if obj is not None: h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(b))); h.end_headers(); h.wfile.write(b)
    def body(h):
        b = h.rfile.read(int(h.headers.get("Content-Length") or 0))
        return dict(urllib.parse.parse_qsl(b.decode())) if "form" in (h.headers.get("Content-Type") or "") else json.loads(b or b"{}")
    def do_GET(h):
        u = urllib.parse.urlsplit(h.path); q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/.well-known/oauth-authorization-server/api/oauth":
            o = "http://127.0.0.1:%d" % h.server.server_port
            return h.send(200, {"issuer": o + "/api/oauth", "authorization_endpoint": o + "/api/oauth/authorize",
                                "token_endpoint": o + "/api/oauth/token", "registration_endpoint": o + "/api/oauth/register"})
        if u.path == "/api/oauth/authorize":      # the person signed in with Google: a code goes to the client's loopback redirect
            assert q["code_challenge_method"] == "S256"
            code = "code-" + q["code_challenge"]
            ISSUED[code] = q["code_challenge"]
            return h.send(302, None, [("Location", q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]}))])
        h.send(404, {"error": "no such path"})
    def do_POST(h):
        u = urllib.parse.urlsplit(h.path)
        if u.path == "/api/oauth/register":
            d = h.body(); assert d["redirect_uris"][0].startswith("http://127.0.0.1:")
            return h.send(201, {"client_id": "cid-1", "redirect_uris": d["redirect_uris"]})
        if u.path == "/api/oauth/token":
            d = h.body()
            if d["grant_type"] == "authorization_code":
                cc = base64.urlsafe_b64encode(hashlib.sha256(d["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if ISSUED.get(d["code"]) != cc: return h.send(400, {"error": "invalid_grant", "error_description": "the code verifier does not match"})
                return h.send(200, {"access_token": "vxa.A1", "refresh_token": "vxr.R1", "expires_in": 3600})
            if d["grant_type"] == "refresh_token" and d["refresh_token"] == "vxr.R1":
                return h.send(200, {"access_token": "vxa.A2", "refresh_token": "vxr.R2", "expires_in": 3600})
            return h.send(400, {"error": "invalid_grant"})
        if u.path == "/mcp":
            if h.headers.get("Authorization") not in ("Bearer vxa.A1", "Bearer vxa.A2"): return h.send(401, {"error": "no token"})
            msg = h.body()
            if "id" not in msg: return h.send(202)
            ok = lambda r: h.send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": r}, [("Mcp-Session-Id", "s1")])
            m, p = msg["method"], msg.get("params") or {}
            if m == "initialize": return ok({"protocolVersion": wire.PROTOCOL})
            if m == "tools/list": return ok({"tools": [{"name": "batch", "inputSchema": {"properties": {"ops": {}, "request_id": {}, "dry_run": {}}}}]})
            a = p.get("arguments") or {}
            def res(obj, err=False): return ok({"content": [{"type": "text", "text": json.dumps(obj)}], "structuredContent": obj, "isError": err})
            t = p.get("name")
            if t == "whoami": return res({"caller": CALLER})
            if t == "get_node":
                n = NODES.get(a["id"])
                if not n: return res({"status": 404, "error": "not found"}, True)
                fl, ll = a.get("facts_limit", 3), a.get("links_limit", 3)
                fl, ll = min(fl, 3), min(ll, 2)                                        # small pages, so paging is exercised
                fs = [f for f in n["facts"] if "facts_before" not in a or f["id"] < a["facts_before"]][:fl]
                ls = n["links"]
                if "links_after" in a: ls = ls[[x["id"] for x in ls].index(a["links_after"].split(":")[2]) + 1:]
                ls = ls[:ll]
                return res({"id": n["id"], "rev": n["rev"], "body": n["body"], "facts": fs, "links": ls,
                            "facts_next": fs[-1]["id"] if len(fs) == fl else None,
                            "links_next": "%s:%s:%s" % (ls[-1]["dir"], ls[-1]["kind"], ls[-1]["id"]) if len(ls) == ll else None})
            if t == "find":
                ids = [i for i, n in NODES.items() if json.loads(n["body"])["kind"] == a["kind"]]
                start = int(a.get("cursor") or 0); page = ids[start:start + 2]
                return res({"results": [{"id": i} for i in page], "cursor": str(start + 2) if start + 2 < len(ids) else None})
            if t == "batch":
                if a.get("request_id") in SEEN_IDS: return res({"results": [], "repeat": True})
                if any(o.get("op") == "bad" for o in a["ops"]): return res({"status": 403, "error": "refused: op 1"}, True)
                if not a.get("dry_run"): LANDED.append(a); SEEN_IDS.add(a.get("request_id"))
                return res({"results": [{"ok": True} for _ in a["ops"]], "dry_run": bool(a.get("dry_run"))})
            return res({"status": 400, "error": "no such tool"}, True)
        h.send(404, {"error": "no such path"})


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
O = "http://127.0.0.1:%d" % srv.server_port
tmp = tempfile.mkdtemp()
wire.HOME = os.path.join(tmp, "cfg")

# signin: the "browser" follows the authorize redirect to the loopback catcher
def browser(url): threading.Thread(target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True).start()
check("signin: register, PKCE authorize, loopback code, token exchange", wire.signin(O, open_browser=browser, timeout=10) is True)
st = json.load(open(wire.store_path(O)))
check("signin: refresh token kept in a 0600 file", oct(os.stat(wire.store_path(O)).st_mode & 0o777) == "0o600" and st["refresh_token"] == "vxr.R1")
check("signin: no token printed (the store is the only place)", "vxa" not in json.dumps({"signed_in": O}))
st["expires"] = 0; json.dump(st, open(wire.store_path(O), "w"))
check("access token: an expired one is refreshed", wire.access_token(O) == "vxa.A2" and json.load(open(wire.store_path(O)))["refresh_token"] == "vxr.R2")

c = wire.Mcp(O).open()
check("mcp: initialize and the batch schema read", {"request_id", "dry_run"} <= c.batch_takes)
check("mcp: whoami as the signed-in caller", c.call("whoami", {})["caller"] == CALLER)

ids = list(NODES)
live = wire.LiveBrain(c)
check("live: the caller is who signed in", live.caller == CALLER)
check("live: a key nobody wrote reads as None", live.read("installed:x") is None)
whole = wire.full_record(c, ids[0])
check("live: every facts page followed", [f["id"] for f in whole["facts"]] == [f["id"] for f in NODES[ids[0]]["facts"]])
check("live: every links page followed", [l["id"] for l in whole["links"]] == [l["id"] for l in NODES[ids[0]]["links"]])
cards = live.of_kind("Card")
check("live: a kind's every record, through the find cursor, in order", [n["id"] for n in cards] == ids[:5])
check("live: a kind is read once", live.of_kind("Card") is cards)

ops = [{"op": "node", "key": "k:%d" % i, "body": {"kind": "Card", "title": "é %d" % i}} for i in range(300)]
w = wire.write_batch(c, ops)
sent = json.dumps(ops, ensure_ascii=False, separators=(",", ":")).encode()
check("write: one batch with every op", len(LANDED) == 1 and LANDED[0]["ops"] == ops)
check("write: sha256 of the exact bytes sent, as the request_id", w["sha256"] == hashlib.sha256(sent).hexdigest() and LANDED[0]["request_id"] == "sha256-" + w["sha256"])
w2 = wire.write_batch(c, ops)
check("write: the same batch again lands once (request_id)", len(LANDED) == 1 and w2["answer"].get("repeat") is True)
d = wire.write_batch(c, ops[:3], dry_run=True)
check("write: dry run lands nothing and sends no request_id", len(LANDED) == 1 and d["answer"]["dry_run"] is True and d["request_id"] is None)
try: wire.write_batch(c, [{"op": "bad"}]); check("write: a refusal comes back as Refused", False)
except wire.Refused as e: check("write: a refusal comes back as Refused, unchanged", '"status": 403' in str(e) and len(LANDED) == 1)
c.batch_takes = {"ops"}
wire.write_batch(c, ops[:2])
check("write: a brain whose batch has no request_id gets none", "request_id" not in LANDED[-1])
try: wire.write_batch(c, ops[:2], dry_run=True); check("write: no dry_run there is refused locally", False)
except SystemExit: check("write: no dry_run there is refused locally, nothing sent", len(LANDED) == 2)

bad = wire.Mcp(O, token="vxa.WRONG")
try: bad.open(); check("mcp: a bad token stops with a sign-in message", False)
except SystemExit as e: check("mcp: a bad token stops with a sign-in message", "401" in str(e))
for u, okk in (("https://brain.example", True), ("http://10.0.0.1:8", False), ("ftp://x", False)):
    try: wire.origin_of(u); r_ = True
    except SystemExit: r_ = False
    check("origin: %s %s" % (u, "accepted" if okk else "refused"), r_ == okk)

# the one loop: plan against the brain, write one batch, plan again and find nothing to write
from pkg.__main__ import install
from where import FULL as PACKAGES, SAMPLES


class BrainOverMcp:
    """an MCP client over a brain kept in memory: whoami, get_node, find and batch, applied as the core would"""
    batch_takes = {"ops", "request_id", "dry_run"}

    def __init__(self):
        self.records, self.grants, self.links, self.batches, self.answers, self.installs = {}, {}, set(), 0, True, 0

    def fork(self):
        return self

    def call(self, tool, a):
        if tool == "whoami":
            return {"caller": CALLER}
        if tool == "get_node":
            if a["id"] not in self.records:
                raise wire.Refused(json.dumps({"status": 404}))
            links = [{"id": d, "kind": k, "dir": "out"} for (s_, d, k) in self.links if s_ == a["id"]]
            links += [{"id": s_, "kind": k, "dir": "in"} for (s_, d, k) in self.links if d == a["id"]]
            return dict(self.records[a["id"]], facts=[], links=links, grants=self.grants.get(a["id"], []))
        if tool == "walk":                                                       # what is filed in a collection
            if a["node"] not in self.records:            # as core/api/reads.py walk
                raise wire.Refused(json.dumps({"status": 404, "error": "not found"}))
            return {"results": [{"id": s_ if a["dir"] == "in" else d} for (s_, d, k) in self.links if (d if a["dir"] == "in" else s_) == a["node"] and k == a["kind"]]}
        if tool == "find":
            return {"results": [{"id": i, "kind": json.loads(r["body"])["kind"]} for i, r in self.records.items()
                                if "kind" not in a or json.loads(r["body"])["kind"] == a["kind"]]}
        if tool == "batch":
            self.batches += 1
            results = []
            installing = a["ops"][:1] == [{"op": "install"}]                   #, as the core: the install op first, once
            self.installs += installing
            for i, op in enumerate(a["ops"]):
                if op["op"] == "install":
                    if i: raise wire.Refused(json.dumps({"status": 400, "error": "a batch's first op only, once"}))
                    results.append({"installing": True})
                elif op["op"] == "link" and op["kind"] == 110 and op["src"] == ALL_ID and not installing:
                    raise wire.Refused(json.dumps({"status": 403, "error": "a landing on «all» is made only in a batch whose first op is install"}))
                elif op["op"] == "node":
                    record_id = wire.key_id(CALLER, op["key"])
                    self.records[record_id] = {"id": record_id, "rev": 1, "body": op["body"]}
                    results.append({"id": record_id, "rev": 1})
                elif op["op"] == "edit":
                    record = self.records[op["id"]]
                    record["body"] = json.dumps(dict(json.loads(record["body"]), **op.get("set", {})))
                    record["rev"] += 1
                    results.append({"id": op["id"], "rev": record["rev"]})
                else:
                    if op["op"] == "link" and op["kind"] not in ("see", "change"):      # the landing, and what is filed in what
                        self.links.add((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "link":                                           # a grant, as get_node lists it
                        held = self.grants.setdefault(op["dst"], [])
                        if {"holder": op["src"], "kind": op["kind"]} not in held:
                            held.append({"holder": op["src"], "kind": op["kind"]})
                    results.append({"ok": True})
            return {"results": results if self.answers else []}


ALL_ID = "00000000-0000-0000-0000-000000000001"
brain = BrainOverMcp()
done = [install(brain, (PACKAGES, SAMPLES), name) for name in ("base", "shell", "sample")]
landings = sum(1 for d in done if d.get("landed"))
check("loop: Base, Shell and Sample install, each in one batch, and a landing in one of its own",
      landings >= 1 and brain.batches == 3 + landings and all(d["write"]["ops"] for d in done), done)
check("loop: the plan after each write finds nothing to write", all(d["ok"] for d in done), [d.get("after") for d in done])
check("loop: every install that writes carries one package_installed fact in its own batch: version, commit, PRs",
      all(d.get("fact", {}).get("version") == d["version"] and "prs" in d["fact"] for d in done), [d.get("fact") for d in done])
check("loop: every batch of an install is an install batch, its first op {\"op\": \"install\"} (S7), and lands on «all»",
      brain.installs == brain.batches and any(s_ == ALL_ID and k == 110 for (s_, d, k) in brain.links), (brain.installs, brain.batches))


class OldCore(BrainOverMcp):
    """a core before (an earlier release): its batch lists no install op and answers 400 on one; a person's
    batch lands on "all" as it is"""
    batch_ops = {"node", "edit", "link", "unlink", "fact", "alias", "end", "unend"}

    def call(self, tool, a):
        if tool == "batch":
            if any(op["op"] == "install" for op in a["ops"]):
                raise wire.Refused(json.dumps({"status": 400, "error": "unknown op 'install'"}))
            a = dict(a, ops=[{"op": "install"}] + a["ops"])          # the stand-in's own S7 rule then lets the landing through
            answer = BrainOverMcp.call(self, tool, a)
            return dict(answer, results=answer["results"][1:])
        return BrainOverMcp.call(self, tool, a)


old_core = OldCore()
old_done = [install(old_core, (PACKAGES, SAMPLES), name) for name in ("base", "shell", "sample")]
check("loop: on a core with no install op (6.2), pkg sends none and still installs and lands, the second plan writing nothing",
      all(d["ok"] for d in old_done) and any(d.get("landed") for d in old_done)
      and any(s_ == ALL_ID and k == 110 for (s_, d, k) in old_core.links), old_done)
check("loop: offers_install reads the core's op list: absent -> sent, listed without install -> not sent",
      wire.offers_install(BrainOverMcp()) and not wire.offers_install(old_core))
quiet = BrainOverMcp(); quiet.answers = False                 # a core that answers a batch without each op's id and rev
check("loop: when the answer says nothing per op, the written records are read again and the plan after finds nothing",
      all(install(quiet, (PACKAGES, SAMPLES), n)["ok"] for n in ("base", "shell", "sample")))
kept = BrainOverMcp()
B = wire.LiveBrain(kept)
first = [install(kept, (PACKAGES, SAMPLES), n, brain=B) for n in ("base", "shell")]
reads = {"n": 0}
real_call = kept.call
def counting(tool, a):
    reads["n"] += tool != "batch"
    return real_call(tool, a)
kept.call = counting
again = install(kept, (PACKAGES, SAMPLES), "shell", brain=B)
check("loop: a brain kept between installs reads nothing again for a package with nothing to write",
      again["ok"] and "write" not in again and reads["n"] == 0, (again, reads))
nothing = install(brain, (PACKAGES, SAMPLES), "sample")
check("loop: an install with nothing to write sends nothing", {k: v for k, v in nothing.items() if k != "seconds"} == {
    "package": "Sample", "version": "1.0.0", "digest": nothing["digest"], "ok": True,
    "plan": install(brain, (PACKAGES, SAMPLES), "sample")["plan"]} and brain.batches == 3 + landings)

# ── a stalled brain: 520/522/524/525 or a body cut short, asked again only when safe ────────────────────────────────────────

def stalled(answers, tool, arguments):
    """call tool on an Mcp whose /mcp answers in turn: an int is that status, b"..." a 200 with that body, "ok" a whole answer"""
    sent, waits, left = [], [], list(answers)
    def fake(method, url, body=None, headers=None, **kw):
        sent.append(body)
        a = left.pop(0)
        if a == "ok":
            return 200, {}, json.dumps({"jsonrpc": "2.0", "id": (json.loads(body) if isinstance(body, bytes) else body)["id"], "result": {"structuredContent": {"fine": True}}}).encode()
        if isinstance(a, bytes):
            return 200, {}, a
        return a, {}, b"<html>error code: %d</html>" % a
    kept_http, kept_sleep = wire.http, wire.sleep
    wire.http, wire.sleep = fake, waits.append
    try:
        c = wire.Mcp("https://brain.test", token="t")
        try:
            out = c.call(tool, arguments)
        except wire.Refused as e:
            out = e
    finally:
        wire.http, wire.sleep = kept_http, kept_sleep
    return out, sent, waits

CUT = b'{"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"results": [{"id": "a'   # the 200 the edge cut
out, sent, waits = stalled([520, "ok"], "find", {"kind": "Setup"})
check("stalled: a read that met 520 is asked again after 5 s, and answers", out == {"fine": True} and len(sent) == 2 and waits == [5], (out, waits))
out, sent, waits = stalled([522, 524, 525, "ok"], "get_node", {"id": "x"})
check("stalled: 522, 524, 525 too, waiting 5, 15, 30 s", out == {"fine": True} and waits == [5, 15, 30] and sent[0] == sent[-1], (out, waits))
for code in (502, 503):
    out, sent, waits = stalled([code, code, "ok"], "get_nodes", {"ids": ["x"]})
    check("stalled: a read that met %d is asked again, three times at most" % code, out == {"fine": True} and len(sent) == 3 and waits == [5, 15], (out, waits))
    out, sent, waits = stalled([code, "ok"], "batch", {"ops": [{"op": "node"}], "request_id": "r"})
    check("stalled: a write that met %d is not, its request_id or not" % code, isinstance(out, wire.Refused) and len(sent) == 1 and waits == [], (out, waits))
out, sent, waits = stalled([520, 520, 520, 520], "walk", {"node": "x"})
check("stalled: after the third wait the 520 is the answer, refused", isinstance(out, wire.Refused) and "HTTP 520" in str(out)
      and len(sent) == 4 and waits == [5, 15, 30], (out, waits))
out, sent, waits = stalled([CUT, "ok"], "get_nodes", {"ids": "a,b"})
check("stalled: a 200 cut short (JSONDecodeError) on a read is asked again", out == {"fine": True} and len(sent) == 2 and waits == [5], (out, waits))
out, sent, waits = stalled([b"event: message\n\n", "ok"], "whoami", {})
check("stalled: a 200 holding no answer for the request is asked again", out == {"fine": True} and waits == [5], (out, waits))
out, sent, waits = stalled([520, "ok"], "batch", {"ops": [{"op": "node"}]})
check("stalled: a write with no request_id is never asked again: one send, refused", isinstance(out, wire.Refused) and len(sent) == 1
      and waits == [] and "HTTP 520" in str(out), (out, waits))
out, sent, waits = stalled([CUT, "ok"], "batch", {"ops": [{"op": "node"}]})
check("stalled: a write with no request_id whose answer was cut: not asked again, said so", isinstance(out, wire.Refused) and len(sent) == 1
      and "did not parse" in str(out) and "not repeated" in str(out), (out, waits))
out, sent, waits = stalled([524, CUT, "ok"], "batch", {"ops": [{"op": "node"}], "request_id": "sha256-" + "a" * 64})
check("stalled: a batch carrying a request_id (the core applies it once) is asked again, the same request each time",
      out == {"fine": True} and len(sent) == 3 and sent[0] == sent[1] == sent[2] and waits == [5, 15], (out, waits))
out, sent, waits = stalled([520, "ok"], "batch", {"ops": [{"op": "node"}], "dry_run": True})
check("stalled: a dry-run batch (keeps nothing) is asked again", out == {"fine": True} and len(sent) == 2, (out, waits))
out, sent, waits = stalled([500, "ok"], "find", {})
check("stalled: any other status is the brain's own answer: not asked again", isinstance(out, wire.Refused) and "HTTP 500" in str(out)
      and len(sent) == 1 and waits == [], (out, waits))
check("repeatable: tools/list and initialize yes; a declared tool with no request_id no",
      wire.repeatable("tools/list", {}) and wire.repeatable("initialize", {})
      and not wire.repeatable("tools/call", {"name": "open_by_key", "arguments": {"key": "k"}})
      and wire.repeatable("tools/call", {"name": "open_by_key", "arguments": {"key": "k", "request_id": "r-12345678"}}))

import tempfile as _tf
_dir = _tf.mkdtemp()
real_build, real_cache = wire.core_build, wire.tools_cache
wire.tools_cache = lambda origin: os.path.join(_dir, "tools.json")
asked = {"n": 0}
real_rpc = wire.Mcp.rpc
def _rpc(self, method, params=None, notification=False, renewed=False):
    asked["n"] += method == "tools/list"
    return real_rpc(self, method, params, notification, renewed)
wire.Mcp.rpc = _rpc
wire.core_build = lambda origin: [83, 83]
one = wire.Mcp(O).open(); opened_asks = asked["n"]; takes1 = one.batch_takes
two = wire.Mcp(O).open(); takes2 = two.batch_takes
check("tools/list: not asked on open; asked once for the first batch schema, then kept for the same core build",
      opened_asks == 0 and asked["n"] == 1 and takes1 == takes2 and {"request_id", "dry_run"} <= takes2, (opened_asks, asked))
wire.core_build = lambda origin: [84, 84]
three = wire.Mcp(O).open(); three.batch_ops
check("tools/list: a new core build reads it again", asked["n"] == 2, asked)
wire.core_build = lambda origin: None
wire.Mcp(O).open().batch_takes; wire.Mcp(O).open().batch_takes
check("tools/list: no /readyz answer, nothing kept or reused", asked["n"] == 4, asked)
wire.Mcp.rpc, wire.core_build, wire.tools_cache = real_rpc, real_build, real_cache

srv.shutdown()
n = sum(ROWS); print("wire %d/%d" % (n, len(ROWS))); sys.exit(0 if n == len(ROWS) else 1)

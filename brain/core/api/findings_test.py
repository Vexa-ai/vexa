"""core/api/findings_test.py · the smaller findings of an independent run, one line each; every
line failed before the fix and passes after the fix.

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/api/findings_test.py
"""
import glob, http.client, json, os, re, sys, urllib.parse, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import call, token, Checks, API
C = Checks()
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + "/installer"); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
seen = []                                               # every error answer, for the sqlstate scan


def c(*a, **k):
    st, b = call(*a, **k)
    if st >= 400: seen.append(b)
    return st, b


def bad(st, b): return st == 400 and isinstance(b, dict) and "error" in b


def raw(method, path, headers=None):
    u = urllib.parse.urlparse(API); h = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    h.request(method, path, headers=headers or {}); r = h.getresponse(); b = r.read()
    return r.status, r.getheader("Content-Type", ""), r.getheader("Server", ""), b


ana = str(uuid.uuid4()); ta = token(ana); cy = str(uuid.uuid4()); tc = token(cy)
call("POST", "/v1/node", {"id": ana, "body": {"kind": "Person"}}, tok=ta); call("POST", "/v1/node", {"id": cy, "body": {"kind": "Person"}}, tok=tc)
note = call("POST", "/v1/node", {"body": {"kind": "Note", "t": "x"}}, tok=ta)[1]["id"]
q = call("POST", "/v1/node", {"body": {"kind": "Queue"}}, tok=ta)[1]["id"]
# C: the eight causes of HTTP 500 answer 400 in the usual shape
C.add("C1 a raw string request body: 400", bad(*c("POST", "/v1/node", "str", tok=ta)))
def rawpost(path, data, tok):
    u = urllib.parse.urlparse(API); h = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    h.request("POST", path, body=data, headers={"Content-Type": "application/json", "Authorization": "Bearer " + tok}); r = h.getresponse()
    b = r.read(); return r.status, (json.loads(b) if r.getheader("Content-Type", "").startswith("application/json") else b.decode(errors="replace"))
C.add("C2 a raw null request body: 400", bad(*rawpost("/v1/node", b"null", ta)))
C.add("C3 link_kind out of range: 400", bad(*c("GET", "/v1/node/%s?link_kind=99999999999" % note, tok=ta)))
C.add("C4 until not a string: 400", bad(*c("POST", "/v1/link", {"src": cy, "dst": note, "kind": "see", "until": 12345}, tok=ta)))
C.add("C5 a fact source not a string: 400", bad(*c("POST", "/v1/fact", {"node": note, "body": {"a": 1}, "source": {"o": 1}}, tok=ta)))
C.add("C6 a batch op not an object: 400", bad(*c("POST", "/v1/batch", {"ops": [1]}, tok=ta)))
C.add("C7 search with a NUL: 400", bad(*c("GET", "/v1/search?q=%00", tok=ta)))
for v in (1.5, 10**12, True, [5]):
    C.add("C8 claim seconds %r: 400" % (v,), bad(*c("POST", "/v1/claim", {"queue": q, "seconds": v}, tok=ta)))
# G: seconds refused when 0, negative, null or missing
for v in (0, -5, None):
    C.add("G claim seconds %r: 400" % (v,), bad(*c("POST", "/v1/claim", {"queue": q, "seconds": v}, tok=ta)))
C.add("G claim without seconds: 400", bad(*c("POST", "/v1/claim", {"queue": q}, tok=ta)))
C.add("G claim seconds 60 still works (empty queue: 204)", call("POST", "/v1/claim", {"queue": q, "seconds": 60}, tok=ta)[0] == 204)
# J: bodies, dir, trailing paths
C.add("J a node body as a string: 400", bad(*c("POST", "/v1/node", {"body": "just text"}, tok=ta)))
C.add("J a node body as JSON text of a string: 400", bad(*c("POST", "/v1/node", {"body": '"x"'}, tok=ta)))
C.add("J the exact text of a JSON object is still accepted (seeds use it): 201", call("POST", "/v1/node", {"body": '{"kind": "Note"}'}, tok=ta)[0] == 201)
C.add("J a node body as a list: 400", bad(*c("POST", "/v1/node", {"body": [1, 2]}, tok=ta)))
C.add("J an edit body as a string: 400", bad(*c("PUT", "/v1/node/" + note, {"rev": 1, "body": "s"}, tok=ta)))
C.add("J count?dir=sideways: 400", bad(*c("GET", "/v1/count?node=%s&kind=in&dir=sideways" % note, tok=ta)))
C.add("J /v1/whoami/x: 404 no such call", c("GET", "/v1/whoami/x", tok=ta)[0] == 404)
# F: an expired grant does not block a new one
C.add("F an expired grant is added (201) and gives nothing", call("POST", "/v1/link", {"src": cy, "dst": note, "kind": "see", "until": "2020-01-01T00:00:00+00:00"}, tok=ta)[0] == 201
      and call("GET", "/v1/node/" + note, tok=tc)[0] == 404)
C.add("F sharing again without until: 201, and the holder sees it", call("POST", "/v1/link", {"src": cy, "dst": note, "kind": "see"}, tok=ta)[0] == 201
      and call("GET", "/v1/node/" + note, tok=tc)[0] == 200)
C.add("F a live grant still answers «already exists» (409)", c("POST", "/v1/link", {"src": cy, "dst": note, "kind": "see"}, tok=ta)[0] == 409)
# D: no sqlstate in any answer, REST and MCP
c("PUT", "/v1/node/" + note, {"rev": 1, "body": {"kind": "Note", "t": "a"}}, tok=ta); c("PUT", "/v1/node/" + note, {"rev": 1, "body": {"kind": "Note", "t": "stale"}}, tok=ta)
msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "put_node", "arguments": {"id": note, "rev": 1, "body": {"kind": "Note"}}}}
seen.append(call("POST", "/mcp", msg, tok=ta, headers={"Accept": "application/json, text/event-stream"})[1])
C.add("D no answer carries sqlstate (%d error answers scanned, incl. a stale edit and an MCP tool refusal)" % len(seen),
      len(seen) > 20 and not any("sqlstate" in json.dumps(b) for b in seen))
# I: http.server's own refusals in the usual JSON shape, and no Python version in the Server header
for m in ("PATCH", "TRACE"):
    st, ct, sv, b = raw(m, "/v1/whoami")
    C.add("I %s: JSON error answer (%d)" % (m, st), st >= 400 and ct.startswith("application/json") and "error" in json.loads(b or b"{}"))
st, ct, sv, b = raw("GET", "/v1/" + "x" * 70000)
C.add("I an over-long URL: JSON error answer (%d)" % st, st >= 400 and ct.startswith("application/json"))
st, ct, sv, b = raw("HEAD", "/v1/whoami")
C.add("I HEAD: no HTML page (%d %s)" % (st, ct), b"<html" not in b.lower() and (ct == "" or ct.startswith("application/json")))
C.add("I the Server header names no Python version", "Python" not in raw("GET", "/v1/health")[2])
# L: seed bodies name no internal files (the seed sources)
left = [f for f in glob.glob(os.path.join(seed_root(), "product", "**", "*.json"), recursive=True) if re.search(r"core/(sql|api)/", open(f).read())]
C.add("L no seed body under seeds/product names core/sql or core/api", not left, left)
C.done("findings")

"""POST /v1/tool (draft, operator's call), offline: no database. The signed-in page runs one declared tool as the
signed-in person, through the same mcp.call_tool /mcp tools/call runs, and nothing else gets in.
  python3 core/tests/api/tools/test_tool_door.py
  * the signed-in person, from this site's own page: the answer equals tools/call's result for the same tool and inputs, and the write
    runs with the same caller, the same filled steps ($in, $own), the same existing "unend" key and the same agent claim as a batch
    from the same page ("browser");
  * refused before any credential is read: an Authorization header (any), Sec-Fetch-Site absent / none / same-site / cross-site,
    an Origin not this site's, no Origin; then no cookie (or a dead one) is 401;
  * a tool not offered to this caller is 404, a core call (mcp.GENERIC) 403, a body over the cap 413, another field 400.
The database half (a fresh install, the real declared tools, the same answer as /mcp): core/tests/93_tool_door.py."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import endpoint
from core.api.records import batch
from core.api.records import erase
from core.api.records import keys
from core.api.records import operations
from core.api.request import context
from core.api.request import transaction
from core.api.server import handler
from core.api.server import routes
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.tools import declared_tools
from core.api.tools import generic_tools
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import http.client, importlib.abc, importlib.machinery, io, json, os, sys, types


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):   # the server loads with no database driver
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")

C = client.Checks()
ME, OTHER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
T1, T2 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SITE = "https://brain.example.org"
SAYS = {"type": "object", "properties": {"says": {"type": "string"}}, "required": ["says"], "additionalProperties": False}
NONE = {"type": "object", "properties": {}, "required": []}
TOOLS = {   # what mcp.declared answers for ME: the tools its /mcp tools/list offers
    "allow_reading": {"kind": "Tool", "name": "allow_reading", "id": T1, "rev": 1, "vouched": False, "input_schema": SAYS,
                      "calls": [{"op": "node", "key": "tool:%s:choice" % T1, "body": {"kind": "Note", "says": {"$in": "says"}}, "existing": "unend"}]},
    "stop_reading": {"kind": "Tool", "name": "stop_reading", "id": T1, "rev": 1, "vouched": False, "input_schema": NONE,
                     "calls": [{"op": "end", "id": {"$own": "choice"}, "reason": "stopped"}]},
}
WRITTEN, SEEN = [], set()
declared_tools.declared = lambda me, coll=None: {n: (t, "cccccccc-cccc-4ccc-8ccc-cccccccccccc", False) for n, t in TOOLS.items()} if me == ME else {}
transaction.may_see = lambda me, node: (str(me), str(node)) in SEEN
erase.not_ended = lambda me: me


def write(me, ops, pre=None, post=None, rid=None, dry=False, sent=None, make=None, *, account_folders=()):
    WRITTEN.append({"me": me, "ops": ops, "agent": context.AGENT.v, "repress": context.AGENT.repress, "session": context.AGENT.session})
    return [{"id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd", "rev": 1}]


batch.write = write
context.AGENT.repress = frozenset()
config.CFG = {"session_cookie": "brain-session", "origin": SITE, "k_session": b"k"}
session.session = lambda cfg, h: ME if session.cookies(h).get("brain-session") == "live" else None
sealed_values.unseal = lambda k, v: {"p": ME}
LIVE = {"Cookie": "brain-session=live", "Origin": SITE, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}


class Req(handler.H):
    """one request through H.route, as the server reads it, with no socket"""
    def __init__(s, body, headers, path="/v1/tool", method="POST"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        s.path, s.command, s.rfile, s.close_connection = path, method, io.BytesIO(raw), False
        s.headers = http.client.HTTPMessage()
        for k, v in headers.items():
            if v is not None: s.headers[k] = v
        if "Content-Length" not in headers: s.headers["Content-Length"] = str(len(raw))
        s.status = s.out = None
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()): s.status, s.out = status, obj


def door(body, **hd):
    WRITTEN.clear()
    r = Req(body, {k.replace("_", "-"): v for k, v in dict(LIVE, **hd).items()}); r.route("POST")
    return r.status, r.out


def via_mcp(name, args):
    WRITTEN.clear()
    context.AGENT.v = context.BROWSER_CLAIM; context.AGENT.session = None     # the claim a browser session carries (H.caller), as on the door
    out = endpoint.handle(ME, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
    return out, list(WRITTEN)


# ── the signed-in person: the same result as /mcp tools/call, the same write ─────────────────────────────────────────────
want, wrote_mcp = via_mcp("allow_reading", {"says": "yes"})
st, out = door({"name": "allow_reading", "args": {"says": "yes"}})
C.add("the signed-in person runs a declared tool: 200, the result object tools/call answers", st == 200 and out == want, (st, out, want))
C.add("...one write, as the person, the $in filled, existing out of the op and its key in AGENT.repress (as /mcp)",
      WRITTEN == wrote_mcp and WRITTEN[0]["me"] == ME and WRITTEN[0]["ops"][0]["body"]["says"] == "yes"
      and "existing" not in WRITTEN[0]["ops"][0] and WRITTEN[0]["repress"] == frozenset({"tool:%s:choice" % T1}), (WRITTEN, wrote_mcp))
C.add("...with the session's own agent claim («browser», as a batch from the page), no MCP session",
      WRITTEN[0]["agent"] == context.BROWSER_CLAIM and WRITTEN[0]["session"] is None, WRITTEN)
C.add("...and isError false, structuredContent the core's answer", out["isError"] is False and out["structuredContent"]["tool"] == T1, out)

OWN = keys.key_id(ME, "tool:%s:choice" % T1)
SEEN.add((ME, OWN))
want, wrote_mcp = via_mcp("stop_reading", {})
st, out = door({"name": "stop_reading"})
C.add("$own: the caller's own node this tool keyed, the same id as via /mcp", st == 200 and out == want and WRITTEN == wrote_mcp
      and WRITTEN[0]["ops"][0]["id"] == OWN, (st, out, WRITTEN))
SEEN.discard((ME, OWN))
want, _ = via_mcp("stop_reading", {})
st, out = door({"name": "stop_reading"})
C.add("$own with nothing there: 404 not_found, nothing written, as /mcp's error result says",
      st == 404 and out.get("reason") == "not_found" and not WRITTEN and want["isError"] and want["structuredContent"]["status"] == 404, (st, out, want))
st, out = door({"name": "allow_reading", "args": {"says": "yes", "request_id": "press-0001"}})
C.add("args carries request_id as on /mcp", st == 200, (st, out))

# ── refused before any credential is read ───────────────────────────────────────────────────────────────────────────────
GOOD = {"name": "allow_reading", "args": {"says": "yes"}}
for why, hd in (("a Bearer token", {"Authorization": "Bearer x.y"}), ("a connector token", {"Authorization": "Bearer vxa.x"}),
                ("an empty Authorization header", {"Authorization": ""}), ("no Sec-Fetch-Site", {"Sec_Fetch_Site": None}),
                ("Sec-Fetch-Site none", {"Sec_Fetch_Site": "none"}), ("Sec-Fetch-Site same-site", {"Sec_Fetch_Site": "same-site"}),
                ("Sec-Fetch-Site cross-site", {"Sec_Fetch_Site": "cross-site"}), ("another Origin", {"Origin": "https://evil.example"}),
                ("Origin null", {"Origin": "null"}), ("no Origin", {"Origin": None}),
                ("a token and no cookie", {"Authorization": "Bearer x.y", "Cookie": None})):
    st, out = door(GOOD, **hd)
    C.add("%s: 403, nothing runs" % why, st == 403 and not WRITTEN, (st, out))
st, out = door(GOOD, Cookie=None)
C.add("no cookie: 401", st == 401 and not WRITTEN, (st, out))
st, out = door(GOOD, Cookie="brain-session=dead")
C.add("a dead cookie: 401", st == 401 and not WRITTEN, (st, out))
st, out = door(GOOD, Cookie="other=1")
C.add("only another cookie: 401", st == 401 and not WRITTEN, (st, out))

# ── which tools, which body ─────────────────────────────────────────────────────────────────────────────────────────────
st, out = door({"name": "someone_elses_tool"})
C.add("a tool not offered to this caller: 404", st == 404 and not WRITTEN, (st, out))
for n in generic_tools.GENERIC:
    st, out = door({"name": n, "args": {}})
    C.add("the core call %s: 403 not_declared" % n, st == 403 and out.get("reason") == "not_declared" and not WRITTEN, (st, out))
st, out = door(b"x" * (operations.BODY_MAX + 1))
C.add("a body over the cap: 413", st == 413 and not WRITTEN, (st, out))
for why, b in (("another field", dict(GOOD, request_id="press-0001")), ("no name", {"args": {}}), ("a name not a string", {"name": 7}),
               ("args not an object", {"name": "allow_reading", "args": []}), ("not an object", [GOOD])):
    st, out = door(b)
    C.add("%s: 400" % why, st == 400 and not WRITTEN, (st, out))
st, out = door({"name": "allow_reading", "args": {"says": "yes", "x": 1}})
C.add("an input the tool does not declare: 400, as on /mcp", st == 400 and not WRITTEN, (st, out))
r = Req(GOOD, LIVE, method="GET"); r.route("GET")
C.add("GET /v1/tool: not a door (404)", r.status == 404, (r.status, r.out))

# ── the row ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
row = [d for d in routes.V1 if d.call == "tool"]
C.add("one row in V1, auth session, POST only", len(row) == 1 and row[0].auth == "session" and row[0].methods == ("POST",), row)
C.add("no other row is session-only", [d.name for d in routes.V1 if d.auth == "session"] == ["tool"])
C.done("tool door (offline)")

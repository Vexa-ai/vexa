"""A write may carry `expect`, the person its page was loaded for: refused when somebody else is signed in now. Offline, no database.
  python3 core/tests/api/server/test_page_person.py
  * every write row of V1 takes the field, and POST /v1/tool; no read does;
  * the person signed in now: the write runs, and the field is not in what is written;
  * somebody else: 409 session_changed, nothing runs, and a request id sent with it is never looked up;
  * not a person's id: 400; no field: as before; a bearer token is held to it too;
  * the door of a named Connection: the same, and nothing is sent to the service;
  * the two golden examples get the answers they hold."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import glob
import http.client
import io
import json

from core.api.connections import broker
from core.api.connections import calls as connections_calls
from core.api.connections import reader
from core.api.records import batch
from core.api.records import bytes as records_bytes
from core.api.records import erase
from core.api.records import life
from core.api.records import releases
from core.api.records import requests
from core.api.records import signed
from core.api.request import caller_tokens
from core.api.request import errors
from core.api.runs import claim
from core.api.server import handler
from core.api.server import routes
from core.api.signin import accounts_for_tests
from core.api.signin import config
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.tools import call as tools_call
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks()
ME, OTHER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
NODE = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SITE = "https://brain.example.org"
RAN = []


def ran(answer):
    def f(*a, **k): RAN.append((a, k)); return answer
    return f


MADE = {"id": NODE, "rev": 1}
batch.write = ran([MADE])
claim.claim, claim.done = ran({"item": NODE}), ran({"item": NODE, "done": True})
releases.apply, signed.sign, signed.erase = ran({}), ran({}), ran({})
life.set_now = ran({"id": NODE, "now": {}})
records_bytes.put_bytes, tools_call.run_tool = ran(MADE), ran({"isError": False})
accounts_for_tests.test_new, accounts_for_tests.test_enter = ran({"person": OTHER}), ran({"person": OTHER})
requests.once = lambda me, run, *a: ran({})(me, *a)         # vouch and setting: what is kept and compared, without the function itself
erase.not_ended = erase.not_erased = lambda me: me
config.CFG = {"session_cookie": "brain-session", "origin": SITE, "k_session": b"k"}
session.session = lambda cfg, h: ME if session.cookies(h).get("brain-session") == "live" else None
sealed_values.unseal = lambda k, v: {"p": ME, "s": "session"}
LIVE = {"Cookie": "brain-session=live", "Origin": SITE, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}


class Req(handler.H):
    """one request through H.route, as the server reads it, with no socket"""
    def __init__(s, method, path, body, headers=LIVE):
        raw = json.dumps(body).encode()
        s.path, s.command, s.rfile, s.close_connection = path, method, io.BytesIO(raw), False
        s.headers = http.client.HTTPMessage()
        for k, v in dict(headers, **{"Content-Length": str(len(raw))}).items(): s.headers[k] = v
        s.status = s.out = None
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()): s.status, s.out = status, obj


def ask(method, path, body, headers=LIVE):
    RAN.clear(); r = Req(method, path, body, headers); r.route(method)
    return r.status, r.out


# ---- the rows
WRITES = [d for d in routes.V1 if "request_id?" in d.body or d.name == "tool"]
C.add("every write row and the tool row take the field, once", len(WRITES) > 15 and all(d.body.count("expect?") == 1 for d in WRITES), [d.name for d in WRITES if "expect?" not in d.body])
C.add("no other row does", not [d.name for d in routes.V1 if d not in WRITES and "expect?" in d.body + d.query])

# ---- each door, as the person signed in now, as somebody else, and without the field
DOORS = (("POST", "/v1/node", {"body": {"kind": "Item"}}), ("PUT", "/v1/node/" + NODE, {"rev": 1, "set": {"a": 1}}),
         ("POST", "/v1/link", {"src": ME, "dst": NODE, "kind": "see"}), ("DELETE", "/v1/link", {"src": ME, "dst": NODE, "kind": "see"}),
         ("POST", "/v1/fact", {"node": NODE, "body": {}, "source": "x"}), ("POST", "/v1/batch", {"ops": [{"op": "end", "id": NODE}]}),
         ("POST", "/v1/bytes", {"content": ""}), ("POST", "/v1/apply", {"releases": []}), ("POST", "/v1/done", {"item": NODE, "lease": "l"}),
         ("POST", "/v1/sign", {"content": "{}"}), ("POST", "/v1/erase", {"content": "{}"}), ("POST", "/v1/tool", {"name": "a_tool"}),
         ("PUT", "/v1/bytes/" + NODE, {"content": "", "rev": 1}), ("POST", "/v1/bytes/" + NODE, {"content": "", "rev": 1}),
         ("POST", "/v1/claim", {"queue": NODE}), ("POST", "/v1/setting", {"key": "worker_on", "value": True}),
         ("POST", "/v1/test-account", {}), ("POST", "/v1/test-account/%s/enter" % OTHER, {}), ("PUT", "/v1/node/%s/now" % NODE, {"pinned": True}))
VOUCH = ("POST", "/v1/vouch", {"node": NODE, "rev": 1})         # never by the browser's session: asked below, with a token
def row(m, p): parts = p.split("/")[2:]; return routes.door(m, parts[0], parts, ("required", "connector", "session"))
asked = [row(m, p) for m, p, _ in (*DOORS, VOUCH)]
C.add("every row that takes the field is asked here", not [d.name for d in WRITES if d not in asked], [d.name for d in WRITES if d not in asked])


def held(m, p, body, headers=LIVE):
    """one door as it is, from a page loaded for this person, and from one loaded for somebody else"""
    st, out = ask(m, p, body, headers); plain = repr(RAN)
    C.add("%s %s without the field runs" % (m, p), st in (200, 201) and len(RAN) == 1, (st, out))
    st, out = ask(m, p, dict(body, expect=ME), headers)
    C.add("%s %s from a page loaded for this person: the same call, without the field" % (m, p), st in (200, 201) and repr(RAN) == plain, (st, out, RAN, plain))
    st, out = ask(m, p, dict(body, expect=OTHER), headers)
    C.add("%s %s from a page loaded for somebody else: 409 session_changed, nothing runs" % (m, p),
          st == 409 and out.get("reason") == "session_changed" and not RAN, (st, out, RAN))


for door in DOORS: held(*door)
for bad in (None, "", 7, "someone", [ME], ME + " "):
    st, out = ask("POST", "/v1/node", {"body": {}, "expect": bad})
    C.add("expect %r: 400, nothing runs" % (bad,), st == 400 and not RAN, (st, out))
st, out = ask("POST", "/v1/node", {"body": {}, "expect": OTHER, "request_id": "press-0001"})
C.add("a request id with it: refused before a kept answer is looked for", st == 409 and out.get("reason") == "session_changed" and not RAN, (st, out))
caller_tokens.check, caller_tokens.agent_of = lambda pub, t: (ME, None), lambda t: None
handler.caller.writers.sealed_identity, handler.caller.writers.worker_identity = lambda c: False, lambda: None
for who, want in ((ME, 201), (OTHER, 409)):
    st, out = ask("POST", "/v1/node", {"body": {}, "expect": who}, {"Authorization": "Bearer x.y"})
    C.add("a bearer token is held to it too: %d" % want, st == want and len(RAN) == (want == 201), (st, out))
held(*VOUCH, {"Authorization": "Bearer x.y"})

# ---- the door of a named Connection
connections_calls.CFG = {"on": 1}
reader.door_settings = lambda: {"connection": "svc", "automation": NODE, "broker": NODE, "reader_calls": {}}
broker.door_request = lambda *a, **k: (RAN.append((a, k)), (200, {}))[1]


def named(body):
    RAN.clear(); r = Req("POST", "/api/connections/svc", body)
    try: reader.door(r, "POST", r.path, "svc", False)
    except errors.Fail as f: return f.status, f.extra
    return r.status, r.out


CALL = {"call": "items.list", "args": {}}
st, out = named(CALL); plain = repr(RAN)
C.add("a named Connection without the field runs", st == 200 and len(RAN) == 1, (st, out))
st, out = named(dict(CALL, expect=ME))
C.add("...from a page loaded for this person: the same call", st == 200 and repr(RAN) == plain, (st, out, RAN))
st, out = named(dict(CALL, expect=OTHER))
C.add("...for somebody else: 409 session_changed, nothing sent", st == 409 and out.get("reason") == "session_changed" and not RAN, (st, out, RAN))

# ---- the golden examples: 44 names the caller, 45 somebody else
GOLD = [json.load(open(f)) for n in ("44", "45") for f in glob.glob(os.path.join(BRAIN, "shared/contracts/api.v1/golden", n + "-*.json"))]
C.add("two golden examples", [g["status"] for g in GOLD] == [201, 409], GOLD)
for g, who in zip(GOLD, (ME, OTHER), strict=True):
    st, out = ask(g["request"]["method"], g["request"]["path"], dict(g["request"]["body"], expect=who))
    C.add("golden: " + g["title"], st == g["status"] and set(out) == set(g["response"]) and (st < 400 or out == g["response"]), (st, out))
C.done("the person a page was loaded for (offline)")

"""Google sign-in in the core (the sign-in): settings refused at start, the pure checks, then the whole flow over HTTP
against a brain-api this test starts itself, with a fake Google token door on loopback (BRAIN_GOOGLE_TEST=1).
  BRAIN_DSN="host=127.0.0.1 port=<stand pg> dbname=brain user=core_app password=spike" BRAIN_SIGNER_KEY=results/api-keys/signer.key \
  BRAIN_PUBKEY=results/api-keys/signer.pub .venv/bin/python core/tests/api/signin/test_signin.py
Needs a stand database (core/api/stand-up.sh db): its fixture's root (fid(1)) is the operator here. Without BRAIN_DSN only the offline
part runs (and it says so: not a pass of the flow)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import assertion
from core.api.connections import calls
from core.api.connections import grants as connections_grants
from core.api.connections import hooks
from core.api.mcp import auth_tokens
from core.api.records import batch
from core.api.records import keys
from core.api.request import caller_tokens
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import attach as signin_attach
from core.api.signin import config
from core.api.signin import confirm
from core.api.signin import credentials
from core.api.signin import new_account
from core.api.signin import owned_people
from core.api.signin import pair
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session as signin_session
from core.api.signin import step_up
from core.api.language import check as language_check
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, hashlib, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time, types, urllib.parse, uuid

C = client.Checks()
HERE = os.path.join(BRAIN, "core", "api")


class FakeServer:
    """stands in for server.py in the offline part"""
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = keys.fid(1)
    ERASED = set()
    @staticmethod
    def erased(p): return p in FakeServer.ERASED


stand_in(FakeServer)
TMP = tempfile.mkdtemp(prefix="signin-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("s3cret-for-test\n")
KEYF = os.path.join(TMP, "state.key"); open(KEYF, "wb").write(os.urandom(32))
BASE = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.googleusercontent.com", "BRAIN_GOOGLE_SECRET_FILE": SECRET, "BRAIN_GOOGLE_ALLOW": "operator@example.com,ana@example.com",
        "BRAIN_GOOGLE_HD": "example.com", "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "BRAIN_OPERATOR": keys.fid(1), "PANEL_ORIGIN": "https://brain.example.com"}


def conf(**kw):
    e = dict(BASE); e.update({k: v for k, v in kw.items() if v is not None})
    for k in [k for k, v in kw.items() if v is None]: e.pop(k, None)
    try: return config.configure(e)
    except SystemExit as x: return "refused: " + str(x)


# ---- 1. start-up refusals -------------------------------------------------------------------------------------------------------
C.add("off: no client id -> None", config.configure({}) is None)
C.add("off but a sign-in setting set -> refused", str(config.configure.__call__) and isinstance(conf(BRAIN_GOOGLE_CLIENT_ID=None), str))
C.add("production shape starts", isinstance(conf(), dict))
for name, kw in [("http origin outside loopback", {"PANEL_ORIGIN": "http://brain.example.com"}), ("origin with a path", {"PANEL_ORIGIN": "https://brain.example.com/x"}),
                 ("no origin", {"PANEL_ORIGIN": None}), ("origin with userinfo", {"PANEL_ORIGIN": "https://a@brain.example.com"}),
                 ("no secret file", {"BRAIN_GOOGLE_SECRET_FILE": None}), ("unreadable secret file", {"BRAIN_GOOGLE_SECRET_FILE": TMP + "/nope"}),
                 ("empty allow-list", {"BRAIN_GOOGLE_ALLOW": ""}), ("wildcard allow", {"BRAIN_GOOGLE_ALLOW": "*@example.com"}),
                 ("address outside hd", {"BRAIN_GOOGLE_ALLOW": "operator@example.com,x@gmail.com"}), ("no hd", {"BRAIN_GOOGLE_HD": None}),
                 ("wildcard hd", {"BRAIN_GOOGLE_HD": "*"}), ("hd as an address", {"BRAIN_GOOGLE_HD": "a@example.com"}),
                 ("operator not allowed", {"BRAIN_GOOGLE_OPERATOR": "boss@example.com"}),   # the operator id is the database's, never BRAIN_OPERATOR
                 ("token door not Google's", {"BRAIN_GOOGLE_TOKEN_URL": "https://evil.example/token"}),
                 ("token door trailing slash", {"BRAIN_GOOGLE_TOKEN_URL": config.TOKEN_URL + "/"}),
                 ("loopback fake without the test flag", {"PANEL_ORIGIN": "http://127.0.0.1:1", "BRAIN_GOOGLE_TOKEN_URL": "http://127.0.0.1:2/token"}),
                 ("test flag on a public origin", {"BRAIN_GOOGLE_TEST": "1"}),
                 ("test flag, public origin, loopback fake", {"BRAIN_GOOGLE_TEST": "1", "BRAIN_GOOGLE_TOKEN_URL": "http://127.0.0.1:2/token"}),
                 ("loopback fake with userinfo", {"BRAIN_GOOGLE_TEST": "1", "PANEL_ORIGIN": "http://127.0.0.1:1", "BRAIN_GOOGLE_TOKEN_URL": "http://127.0.0.1@evil:2/t"}),
                 ("key file without epoch", {"BRAIN_SESSION_KEY_FILE": KEYF}), ("session over 12 h", {"BRAIN_SESSION_SECONDS": "86400"})]:
    r = conf(**kw); C.add("start refused: " + name, isinstance(r, str), r)
r = conf(BRAIN_GOOGLE_TEST="1", PANEL_ORIGIN="http://127.0.0.1:1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:2/token")
C.add("loopback fake starts with the test flag and a loopback origin", isinstance(r, dict) and r["token_url"].startswith("http://127.0.0.1"), r)
a, b = conf(BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="7"), conf(BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="7")
c = conf(BRAIN_SESSION_KEY_FILE=KEYF, BRAIN_SESSION_EPOCH="8")
C.add("one key + one epoch: every replica the same generation and seal", a["gen"] == b["gen"] and a["k_session"] == b["k_session"])
C.add("a new epoch (release): a new generation", a["gen"] != c["gen"])
C.add("no key file: each start its own generation and key", conf()["gen"] != conf()["gen"] and conf()["k_session"] != conf()["k_session"])
C.add("state and session seals use different keys", a["k_state"] != a["k_session"])
C.add("https: __Host- cookies", a["session_cookie"] == "__Host-brain-session" and a["state_cookie"] == "__Host-brain-signin")

# ---- 2. pure checks ------------------------------------------------------------------------------------------------------------
cfg = conf()
for v in ("/panel", "/panel/x?y=1", "/panel%2Fa"): C.add("safe callback keeps %s" % v, sealed_values.safe_callback(v) == v)
for v in ("//evil.com", "/\\evil.com", "https://evil.com", "/%2F%2Fevil.com", "/%252F%252Fevil", "/a@b", "/a b", "/a\tb", "", None, "/" + "a" * 600,
          "/%25252525252F"):
    C.add("safe callback refuses %r" % (v,), sealed_values.safe_callback(v) is None)
C.add("admit: operator, hd example.com", admit.admitted(cfg, "Operator@Example.COM", "example.com"))
for addr, hd in (("operator@example.com", ""), ("operator@example.com", "gmail.com"), ("operator@example.com", "EXAMPLE.COM"), ("operator@example.com", "example.com "),
                 ("operator@example.com", ["example.com"]), ("bob@example.com", "example.com"), ("a@b@example.com", "example.com"), (None, "example.com")):
    C.add("admit refuses %r hd %r" % (addr, hd), not admit.admitted(cfg, addr, hd))
op = keys.fid(1)
C.add("step 72: <OPERATOR>'s address is a person of its subject, never the install root",
      admit.person_of(cfg, "operator@example.com", "111", op) == str(uuid.uuid5(config.PERSON_NS, op + ":111")) != op)
pa = admit.person_of(cfg, "ana@example.com", "222", op)
C.add("another address: a person of its subject, never the operator", pa and pa != op and pa == str(uuid.uuid5(config.PERSON_NS, op + ":222")))
C.add("same address, another subject: another person", admit.person_of(cfg, "ana@example.com", "333", op) != pa)
# an erased account signs up again as a new, empty person; never the tombstone, never the operator's id moved
C.add("after_erase: a live person keeps its id", admit.after_erase(pa) == pa)
FakeServer.ERASED.add(pa); g2 = admit.after_erase(pa)
C.add("after_erase: an erased person gets its next generation's id", g2 not in (None, pa, op), g2)
C.add("after_erase: the next generation is stable (same id on a second sign-in)", admit.after_erase(pa) == g2)
FakeServer.ERASED.add(g2); g3 = admit.after_erase(pa)
C.add("after_erase: erased twice, a third id", g3 not in (None, pa, g2), g3)
C.add("step 72: after_erase: the install root is never signed in as (None)", admit.after_erase(op) is None)
FakeServer.ERASED.clear()
k = os.urandom(32); s = sealed_values.seal(k, {"p": 1})
C.add("seal round trip", sealed_values.unseal(k, s) == {"p": 1})
C.add("a changed seal is refused", sealed_values.unseal(k, s[:-2] + ("AA" if s[-2:] != "AA" else "BB")) is None and sealed_values.unseal(os.urandom(32), s) is None)

# ---- 2b. open sign-in: settings and pure checks ------------------------------------------------------------------
C.add("open sign-in off by default", conf()["open"] is False and not conf()["invited_only"])
ic = conf(BRAIN_OPEN_SIGNIN="invited")
C.add("open sign-in «invited» starts: open persons, only the invite list", isinstance(ic, dict) and ic["open"] and ic["invited_only"])
C.add("open sign-in «1»: everyone, no list read", conf(BRAIN_OPEN_SIGNIN="1")["invited_only"] is False and admit.invited(conf(BRAIN_OPEN_SIGNIN="1"), "x@gmail.com", "s"))
cc = conf(BRAIN_OPEN_SIGNIN="1")
C.add("open sign-in on: starts, with its defaults", isinstance(cc, dict) and cc["open"] and cc["open_nodes"] == 200, cc if isinstance(cc, str) else "")
for name, kw in [("open persons not 0/1", {"BRAIN_OPEN_SIGNIN": "yes"}), ("open persons without a client id", {"BRAIN_OPEN_SIGNIN": "1", "BRAIN_GOOGLE_CLIENT_ID": None}),
                 ("node budget 0", {"BRAIN_OPEN_NODES": "0"}), ("node budget not a number", {"BRAIN_OPEN_NODES": "-5"}),
                 ("rate per address 0", {"BRAIN_OPEN_RATE_ADDRESS": "0"}), ("rate per minute huge", {"BRAIN_OPEN_RATE_MINUTE": "99999"})]:
    r = conf(**kw); C.add("start refused: " + name, isinstance(r, str), r)
C.add("open person: a personal address is admitted in open sign-in", admit.open_person(cc, "Someone@Gmail.com") and admit.mode_of(cc, "someone@gmail.com", "", True) == "c")
C.add("open person: never with the mode off", not admit.open_person(cfg, "someone@gmail.com") and admit.mode_of(cfg, "someone@gmail.com", "", True) is None)
C.add("open person: never where the caller takes no open persons (the MCP connector)", admit.mode_of(cc, "someone@gmail.com", "", False) is None)
for v in ("operator@example.com", "bob@example.com", "x@EXAMPLE.COM", "x@sub.example.com", "x@a.b.example.com", "a b@gmail.com", "a@b@gmail.com", "nodomain@", "@gmail.com", "x@localhost", None, "a@gmail.com\n", "x" * 250 + "@gmail.com"):
    C.add("open person refuses %r" % (v,), not admit.open_person(cc, v))
C.add("allow-list first: the operator's address with its hd is mode a", admit.mode_of(cc, "operator@example.com", "example.com", True) == "a")
C.add("our domain without hd (a consumer account on our address) is neither", admit.mode_of(cc, "operator@example.com", "", True) is None)
rc = conf(BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_RATE_ADDRESS="2", BRAIN_OPEN_RATE_MINUTE="3")
admit.RATE.clear()
C.add("rate: per address 2 a minute", [admit.rate_ok(rc, "r@gmail.com", False) for _ in range(3)] == [True, True, False])
C.add("rate: new persons 3 a minute in all", [admit.rate_ok(rc, "n%d@gmail.com" % i, True) for i in range(4)] == [True, True, True, False])
C.add("rate: a returning open person is not counted as new", admit.rate_ok(rc, "back@gmail.com", False))
admit.RATE.clear()
C.add("open person: a look-alike domain is not ours (x@notexample.com is an open person)", admit.open_person(cc, "x@notexample.com"))
wc = conf(BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_WRITES_MINUTE="5")
C.add("writes a minute: 5, a batch counts each op", [admit.writes_ok(wc, "p1", 3), admit.writes_ok(wc, "p1", 2), admit.writes_ok(wc, "p1", 1),
                                                     admit.writes_ok(wc, "p2", 5)] == [True, True, False, True])
admit.RATE.clear()
# the confirm origin: its settings carry no open sign-in, so an open person is never admitted or kept there
lc = conf(BRAIN_OPEN_SIGNIN="1", PANEL_ORIGIN="http://127.0.0.1:1")
ccf = confirm.configure(lc, {"CONFIRM_ORIGIN": "http://localhost:2", "CONFIRM_PORT": "3"})
C.add("confirm origin: no open sign-in even when the main origin has it", isinstance(ccf, dict) and not ccf.get("open")
      and admit.mode_of(ccf, "x@gmail.com", "", True) is None and not admit.open_person(ccf, "x@gmail.com"))
class _H:
    def __init__(s, cookie): s.headers = {"Cookie": cookie}
cs = sealed_values.seal(ccf["k_session"], {"g": ccf["gen"], "p": str(uuid.uuid4()), "e": "x@gmail.com", "hd": "", "m": "c", "x": int(time.time()) + 600, "s": "z"})
C.add("confirm origin: an open person-mode cookie sealed with its own key is refused", signin_session.session(ccf, _H("%s=%s" % (ccf["session_cookie"], cs))) is None)
_cold = confirm.CFG; confirm.CFG = ccf
C.add("confirm origin: session_caller gives an open cookie no caller (the door answers 401)", confirm.session_caller(_H("%s=%s" % (ccf["session_cookie"], cs))) is None)
ms = sealed_values.seal(lc["k_session"], {"g": lc["gen"], "p": str(uuid.uuid4()), "e": "x@gmail.com", "hd": "", "m": "c", "x": int(time.time()) + 600, "s": "z2"})
C.add("confirm origin: the main origin's open cookie gives no caller there either (under either cookie name)",
      confirm.session_caller(_H("%s=%s" % (ccf["session_cookie"], ms))) is None and confirm.session_caller(_H("%s=%s" % (lc["session_cookie"], ms))) is None)
C.add("confirm origin: no open mark is left set after an open cookie is refused", signin_session.OPEN.v is False)
confirm.CFG = _cold
# the connections broker: an open session is not a session there
_old = (config.CFG, signin_session.session)
config.CFG = cc
def _fake(cfg, h): signin_session.OPEN.v = h.headers.get("Cookie") == "opn"; return "11111111-1111-1111-1111-111111111111"
signin_session.session = _fake
C.add("connections: an open session is refused (allow-list only)", calls.the_session(_H("opn")) is None)
config.CFG, signin_session.session = _old
signin_session.OPEN.v = False
# group hooks (merge of core h on core e): the group door is the broker too, so a limited session (the sign-in's role-neutral mark) is refused there, before any call
class _AG: limited = None
_ag = getattr(FakeServer, "AGENT", None); FakeServer.AGENT = _AG; stand_in(FakeServer)
class _GH:
    path = "/api/connections/hooks"
    headers = {}
    def caller(s, session=False): FakeServer.AGENT.limited = "11111111-1111-1111-1111-111111111111"; return FakeServer.AGENT.limited
    def send(s, st, body, headers=None): s.sent = (st, body); return st
_calls, _oc = [], calls.call
calls.call = lambda *a, **k: _calls.append(a) or (200, {"hook_id": "x"})
for _p in ("/api/connections/hooks", "/api/connections/hook-events"):
    _g = _GH(); _g.path = _p
    _st = hooks.group_hook(_g, {}, _p, {"owner": "22222222-2222-2222-2222-222222222222", "label": "x", "scheme": "hmac", "spec": {"format": "t-v1", "signature_header": "x-signature", "id_field": "id"}})
    C.add("connections: a limited session cannot make or read a group hook (%s): 403, the broker never called" % _p, _st == 403 and not _calls, (_st, _calls))
calls.call = _oc
if _ag is None: del FakeServer.AGENT
else: FakeServer.AGENT = _ag
stand_in(FakeServer)

# ---- 2c. sign-in: what sign-in writes as the Person, offline (steps 1a, 1, 2) -----------------------------------------
W6, FAILS6 = [], set()
class _SK6:
    OPERATOR = keys.fid(1)
    key_id = staticmethod(keys.key_id)
    sid = staticmethod(lambda k: keys.key_id(keys.fid(1), k))
def _w6(caller, ops, post=None):
    W6.append((caller, ops))
    if any(o.get("key") in FAILS6 for o in ops): raise FakeServer.Fail(403, "refused")
    return [{}]
_s6 = (getattr(FakeServer, "write", None), FakeServer.seedkeys, calls.CFG, connections_grants.new_account, connections_grants.first_grant, connections_grants.sign_in_next)
FakeServer.write = staticmethod(_w6); FakeServer.seedkeys = _SK6; stand_in(FakeServer)
P6 = str(uuid.uuid4()); AUTO = str(uuid.uuid4()); BRK = str(uuid.uuid4())
MG6 = str(uuid.uuid4())   # the declared Group, by its id (account.new names a group id, never a key)
ENT = ({"key": "meetings", "body": {"kind": "Collection"}, "rights": [{"group": MG6, "kind": "change"}]},
       {"key": "transcripts", "body": {"kind": "Collection"}, "rights": [{"group": MG6, "kind": "change"}]})
FG = {"connection": "vexa-meetings", "automation": AUTO, "days": 30, "broker": BRK}
calls.CFG = {"on": 1}; connections_grants.new_account = lambda: ENT; connections_grants.first_grant = lambda: dict(FG)
try:
    new_account.account_nodes(P6)
    grp = keys.key_id(P6, "account-group:" + P6); mg = MG6
    C.add("1a sign-in: one write for each declared entry, then the Grant: three writes, all as the Person", [c for c, _ in W6] == [P6] * 3, [c for c, _ in W6])
    C.add("1a sign-in: each Collection at its key in the account group's own key space, with change for the declared Group, in its own write",
          [o for o in W6[0][1]] == [{"op": "node", "space": grp, "key": "meetings", "body": {"kind": "Collection"}, "as": "c"},
                                    {"op": "link", "src": mg, "dst": "c", "kind": "change"}]
          and W6[1][1][0]["key"] == "transcripts" and W6[1][1][0]["space"] == grp, W6[:2])
    g = W6[2][1]
    C.add("1 sign-in: the Grant at the worker's key, its body broker.v1's grant", g[0]["key"] == "grant:vexa-meetings:%s" % AUTO and g[0]["body"]["kind"] == "Grant"
          and g[0]["body"]["person"] == P6 and g[0]["body"]["automation"] == AUTO and not language_check.check("broker.schema.json#/$defs/grant", g[0]["body"]), g[0])
    C.add("1 sign-in: change on it for the broker, see on it and on the account group for the operator, see on the Person for the Grant's automation",
          g[1:] == [{"op": "link", "src": BRK, "dst": "t", "kind": "change"}, {"op": "link", "src": keys.fid(1), "dst": "t", "kind": "see"},
                    {"op": "link", "src": keys.fid(1), "dst": grp, "kind": "see"}, {"op": "link", "src": AUTO, "dst": P6, "kind": "see"}], g[1:])
    C.add("1 the Grant's id is the worker's (worker.grant_of)", new_account.grant_id(P6, FG) == keys.key_id(P6, "grant:vexa-meetings:%s" % AUTO))
    W6.clear(); FAILS6.add("meetings")
    C.add("1a a refused write never refuses the sign-in, and the next entry is still written", new_account.account_nodes(P6) is None and len(W6) == 3 and W6[1][1][0]["key"] == "transcripts")
    W6.clear(); FAILS6.clear(); connections_grants.new_account = lambda: ()
    new_account.account_nodes(P6); C.add("1a no declaration: no Collection written (the Grant still is)", len(W6) == 1 and W6[0][1][0]["key"].startswith("grant:"))
    W6.clear(); connections_grants.first_grant = lambda: None
    new_account.account_nodes(P6); C.add("1 no settings entry: nothing written", W6 == [])
    def _boom(): raise RuntimeError("x")
    connections_grants.new_account = _boom; connections_grants.first_grant = _boom
    C.add("a fault reading the settings never refuses the sign-in", new_account.account_nodes(P6) is None and W6 == [])
    calls.CFG = None; connections_grants.new_account = lambda: ENT; connections_grants.first_grant = lambda: dict(FG)
    new_account.account_nodes(P6)
    C.add("connections off: the account's Collections are still written, each as the Person, and no Grant",
          [(c, ops[0]["key"]) for c, ops in W6] == [(P6, "meetings"), (P6, "transcripts")], W6)
    W6.clear()
    calls.CFG = {"on": 1}
    got = []
    connections_grants.sign_in_next = lambda ss, gid, opened=None: got.append((ss, gid, opened)) or ("https://accounts.google.com/x", ("Set-Cookie", "c"))
    C.add("2 connect_next: the Person's new session and their Grant", new_account.connect_next(P6, "sid1", "a@b", "", "a", None) == ("https://accounts.google.com/x", ("Set-Cookie", "c"))
          and got == [((P6, "sid1", "a@b", ""), new_account.grant_id(P6, FG), None)], got)
    new_account.connect_next(P6, "sid2", "c@gmail.com", "", "c", "g-sub"); C.add("2 connect_next: an open person's subject goes with it", got[-1][2] == ("g-sub",))
    C.add("2 connect_next: the operator's Person connects like any account, with the same Google account",
          new_account.connect_next(keys.fid(1), "s", "d@example.com", "example.com", "a", None) == ("https://accounts.google.com/x", ("Set-Cookie", "c"))
          and got[-1] == ((keys.fid(1), "s", "d@example.com", "example.com"), new_account.grant_id(keys.fid(1), FG), None), got[-1])
    W6.clear(); new_account.account_nodes(keys.fid(1))
    C.add("1 sign-in: the operator's Person gets its Grant like any account, written as itself",
          [c for c, _ in W6] == [keys.fid(1)] * 3 and W6[2][1][0]["key"] == "grant:vexa-meetings:%s" % AUTO and W6[2][1][0]["body"]["person"] == keys.fid(1), W6[-1:])
    connections_grants.sign_in_next = lambda *a, **k: 1 / 0
    C.add("2 connect_next: any fault -> None (the panel)", new_account.connect_next(P6, "s", "a@b", "", "a", None) is None)
finally:
    FakeServer.write, FakeServer.seedkeys, calls.CFG, connections_grants.new_account, connections_grants.first_grant, connections_grants.sign_in_next = _s6
# step 67: an entry's `in` links go in the same write, as the Person (post, run in the write's own transaction), after the node is marked as
# made by its declaration, which every entry's write does
_s67 = (getattr(FakeServer, "write", None), FakeServer.seedkeys, calls.CFG, connections_grants.new_account, connections_grants.first_grant, connections_grants.file_in)   # filer calls file_in by name
W67, FILED67, THERE67 = [], [], set()
class _TX67:
    """the write's transaction: the marks it was asked for; has: the database has the function; fault: what the mark answers"""
    marks, has, fault = [], True, None
    def execute(s, sql, p=()):
        if "to_regprocedure" in sql: return types.SimpleNamespace(fetchone=lambda: (s.has,))
        s.marks.append((sql, p))
        if s.fault: raise s.fault
TX67 = _TX67()
def _w67(caller, ops, post=None):
    if any(o.get("op") == "node" and (caller, o.get("key")) in THERE67 for o in ops): return [{}]   # server.Existing: the key is there, nothing applies
    W67.append((caller, ops, post))
    if post: post(TX67, [{}])
    return [{}]
COL67 = str(uuid.uuid4())
ENT67 = ({"key": "things", "body": {"kind": "Collection"}, "rights": [{"group": MG6, "kind": "change"}], "in": [COL67]},
         {"key": "plain", "body": {"kind": "Collection"}, "rights": [{"group": MG6, "kind": "change"}], "in": []})
FakeServer.write = staticmethod(_w67); FakeServer.seedkeys = _SK6; stand_in(FakeServer)
calls.CFG = {"on": 1}; connections_grants.new_account = lambda: ENT67; connections_grants.first_grant = lambda: None
connections_grants.file_in = lambda c, person, e: FILED67.append((c, person, e["key"], list(e["in"]))) or 1
try:
    P67 = str(uuid.uuid4())
    new_account.account_nodes(P67, grant=False)
    C.add("67 sign-in: an entry with in is written as the Person, its node and rights as before, its in links by a post in the same write",
          [(c, ops[0]["key"], bool(p)) for c, ops, p in W67] == [(P67, "things", True), (P67, "plain", True)]
          and W67[0][1][1:] == [{"op": "link", "src": MG6, "dst": "c", "kind": "change"}], [(c, ops, bool(p)) for c, ops, p in W67])
    C.add("67 sign-in: the post files the Person's node in the declared collection, in the write's transaction", FILED67 == [(TX67, P67, "things", [COL67]), (TX67, P67, "plain", [])], FILED67)
    C.add("67 sign-in: each write marks its node as made by the declaration, with `in` or without", TX67.marks == [("SELECT core_account_mark(%s)", (k,)) for k in ("things", "plain")], TX67.marks)
    C.add("67 sign-in: the post adds no answer to the write (a check-only post answers None)", W67[0][2](TX67, []) is None)
    W67.clear(); FILED67.clear(); TX67.marks.clear(); THERE67.update({(P67, "things"), (P67, "plain")})
    new_account.account_nodes(P67, grant=False)
    C.add("67 a second sign-in (the keys there): nothing written and nothing filed (the backfill files existing accounts)", W67 == [] and FILED67 == [] and TX67.marks == [], (W67, FILED67, TX67.marks))
    W67.clear(); THERE67.clear(); TX67.fault = RuntimeError("refused")
    C.add("67 a mark that is refused refuses the write: no node without it", new_account.new_entries(P67, ENT67) == (0, 2) and FILED67 == [])
    TX67.fault, TX67.has = None, False; TX67.marks.clear()
    C.add("67 a database without the function: the nodes are made, with no mark", new_account.new_entries(P67, ENT67) == (2, 0) and TX67.marks == [])
    TX67.has = True; W67.clear(); connections_grants.file_in = lambda c, person, e: 1 / 0
    new_account.account_nodes(P67, grant=False)
    C.add("67 a fault filing does not refuse the sign-in (the write is the whole of it: the next sign-in or pass tries again)", len(W67) == 2)
finally:
    FakeServer.write, FakeServer.seedkeys, calls.CFG, connections_grants.new_account, connections_grants.first_grant, connections_grants.file_in = _s67
    if _s6[0] is None: del FakeServer.write

# ---- 2d. the Person's name and picture from the verified id token, offline: which claims are taken, and the one merge edit written as the Person ---------------------------------
PIC = "https://lh3.googleusercontent.com/a/ACg8ocK-x_Y=s96-c"
cp = new_account.claims_profile
C.add("profile: a name and a picture on Google's image host are taken", cp({"name": "Olive Operator", "picture": PIC}) == {"name": "Olive Operator", "picture": PIC})
C.add("profile: control characters and runs of spaces in the name become one space", cp({"name": " A\x00\n  B\u2028C "}) == {"name": "A B C"}, cp({"name": " A\x00\n  B\u2028C "}))
C.add("profile: an empty, a non-text or an over-long name is left out", cp({"name": " "}) == {} and cp({"name": 7}) == {} and cp({"name": "x" * 201}) == {})
C.add("profile: a picture that is not https on googleusercontent.com is left out",
      all(cp({"picture": u}) == {} for u in ("http://lh3.googleusercontent.com/a/x", "https://evil.example/a.png", "https://googleusercontent.com.evil.example/a",
                                            "https://lh3.googleusercontent.com/a/x\"onerror", "https://lh3.googleusercontent.com/a/x)y", "https://lh3.googleusercontent.com/a b",
                                            "javascript:alert(1)", "https://lh3.googleusercontent.com/" + "a" * 2050, 5)))
C.add("profile: no name and no picture -> nothing", cp({"sub": "x", "email": "a@b"}) == {})
VW, VR = [], {"r": None}
class _VTx:
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, a): return s
    def fetchone(s): return VR["r"]
_vw, _vt = batch.write, transaction.tx
batch.write = lambda who, ops, *a, **k: VW.append((who, ops))
transaction.tx = lambda who: _VTx()
signinS_kid = "22222222-2222-4222-8222-222222222222"
keys.key_id, _vk = (lambda a, b: signinS_kid), keys.key_id
VC = {"email": "Ana@Example.test", "email_verified": True, "iss": "https://accounts.google.com", "sub": "g-ana"}
P1 = "11111111-1111-4111-8111-111111111111"
got = new_account.verified_email(P1, VC)
facts = [o for w, ops in VW for o in ops if o.get("op") == "fact"]
C.add("verified_email: the operator writes identity:<person> (see for the person) and the verified address as a signin fact",
      got == "ana@example.test" and all(w == keys.OPERATOR for w, _ in VW) and any(o.get("key") == "identity:" + P1 for w, ops in VW for o in ops)
      and any(o.get("op") == "link" and o.get("kind") == "see" and o.get("src") == P1 for w, ops in VW for o in ops)
      and len(facts) == 1 and facts[0]["source"] == "signin" and facts[0]["body"]["email"] == "ana@example.test" and facts[0]["body"]["kind"] == "verified_email", VW)
C.add("the fact names the sign-in it is for (C17: k, the key of its iss and sub)", bool(facts) and facts[0]["body"].get("k") == credentials.credential_key(VC["iss"], VC["sub"]), facts)
VW.clear(); VR["r"] = ({"kind": "verified_email", "email": "ana@example.test"},)
C.add("verified_email: the same address again writes no new fact", new_account.verified_email(P1, VC) is None and not [o for w, ops in VW for o in ops if o.get("op") == "fact"])
VW.clear(); VR["r"] = None
C.add("verified_email: an address Google did not verify writes nothing", new_account.verified_email(P1, dict(VC, email_verified=False)) is None and not VW)
keys.key_id = _vk
batch.write, transaction.tx = _vw, _vt
C.add("profile: a verified email is taken, lower-case", cp({"email": "Ana@Example.TEST", "email_verified": True}) == {"email": "ana@example.test"})
C.add("profile: an email Google did not verify, or of another shape, is left out",
      all(cp(c_) == {} for c_ in ({"email": "a@b.c", "email_verified": False}, {"email": "a@b.c", "email_verified": "true"}, {"email": "a b@c.d", "email_verified": True},
                                  {"email": "a\n@b.c", "email_verified": True}, {"email": "x" * 250 + "@b.c", "email_verified": True}, {"email": 5, "email_verified": True})))
PW, PB = [], {"v": None}
class _Tx:
    def __init__(s, who): s.who = who
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, a): PW.append(("read", s.who)); return s
    def fetchone(s): return PB["v"]
def _pw(caller, ops): PW.append(("write", caller, ops)); return [{}]
_s7 = (getattr(FakeServer, "tx", None), getattr(FakeServer, "write", None))
FakeServer.tx = staticmethod(lambda who: _Tx(who)); FakeServer.write = staticmethod(_pw)
try:
    P7 = str(uuid.uuid4())
    PB["v"] = ('{"kind":"Person"}', 1); new_account.profile(P7, {"name": "Ana B", "picture": PIC})
    C.add("profile: a new Person gets name and picture in one merge edit, at the revision read, read and written as the Person",
          PW == [("read", P7), ("write", P7, [{"op": "edit", "id": P7, "rev": 1, "set": {"name": "Ana B", "picture": PIC}}])], PW)
    PW.clear(); PB["v"] = (json.dumps({"kind": "Person", "name": "Ana B", "picture": PIC}), 2); new_account.profile(P7, {"name": "Ana B", "picture": PIC})
    C.add("profile: the same name and picture again: nothing written", PW == [("read", P7)], PW)
    PW.clear(); new_account.profile(P7, {"name": "Ana C", "picture": PIC})
    C.add("profile: a changed name: only that field, at the current revision", PW[-1] == ("write", P7, [{"op": "edit", "id": P7, "rev": 2, "set": {"name": "Ana C"}}]), PW)
    PW.clear(); new_account.profile(P7, {"name": "Ana B"})
    C.add("profile: no picture in the token: the stored one is kept (nothing unset)", PW == [("read", P7)], PW)
    PW.clear(); PB["v"] = ('{"kind":"Group"}', 1); new_account.profile(P7, {"name": "Ana B"})
    C.add("profile: a node that is not a Person is never edited", PW == [("read", P7)], PW)
    PW.clear(); PB["v"] = None; new_account.profile(P7, {"name": "Ana B"})
    C.add("profile: no node the Person may change: nothing written", PW == [("read", P7)], PW)
    PW.clear(); new_account.profile(P7, {"email": "a@b"})
    C.add("profile: nothing to take from the token: not even a read", PW == [], PW)
    def _wboom(caller, ops): raise FakeServer.Fail(409, "refused")
    FakeServer.write = staticmethod(_wboom); PB["v"] = ('{"kind":"Person"}', 1)
    C.add("profile: a refused edit never refuses the sign-in", new_account.profile(P7, {"name": "Ana B"}) is None)
    FakeServer.tx = staticmethod(lambda who: 1 / 0)
    C.add("profile: a fault reading the node never refuses the sign-in", new_account.profile(P7, {"name": "Ana B"}) is None)
finally:
    for k, v in zip(("tx", "write"), _s7, strict=False):
        if v is None: delattr(FakeServer, k)
        else: setattr(FakeServer, k, v)

# ---- 2e. sign-out reaches every replica (offline): a fact on the pairs node, read back through a cache ----------------------------
FACTS = []
class _FactTx:
    def __init__(s, caller): s.r = None
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, a):
        if q.startswith("INSERT"): FACTS.append(json.loads(a[1]))
        else:
            assert "source = 'signin'" in q and "IN ('signed-out', 'grant-revoked', 'pair-revoked')" in q and "body->>'os' = %s" in q, q
            assert "at > now() - make_interval(secs => %s)" in q and a[1] == pair.REVOKE_LIFE, (q, a)   # bounded: the index serves a range on at
            s.r = next(((1,) for f in FACTS if f["os"] == a[2] and f["kind"] in ("signed-out", "grant-revoked", "pair-revoked")), None)
        return s
    def fetchone(s): return s.r
class _Keys:
    OPERATOR = keys.fid(1)
    @staticmethod
    def key_id(owner, key): return keys.fid(9)
FakeServer.tx, FakeServer.seedkeys, _cfg0 = staticmethod(lambda caller: _FactTx(caller)), _Keys, config.CFG
FakeServer.Existing = type("Existing", (Exception,), {}); stand_in(FakeServer)
FakeServer.write = staticmethod(lambda caller, ops: NODES.append(ops[0]["key"]))
NODES = []
config.CFG = conf()
try:
    C.add("sign-out writes a fact for any session (not only one that approved a code)",
          pair.pair_signout("sess-a") and FACTS == [{"kind": "signed-out", "os": "sess-a"}], FACTS)
    C.add("the revocation lookup's window covers the longest OAuth grant and cookie session",
          pair.REVOKE_LIFE >= auth_tokens.MAX_SECONDS and pair.REVOKE_LIFE >= 12 * 3600, pair.REVOKE_LIFE)
    C.add("sign-out creates the pairs node first when no code was ever approved", NODES == [pair.PAIR_KEY], NODES)
    pair.PREVOKED.clear()
    C.add("a session signed out on another replica is refused here", pair.pair_revoked("sess-a") is True)
    C.add("a session not signed out stays live", pair.pair_revoked("sess-b") is False)
    FACTS.append({"kind": "grant-revoked", "os": "gi-1"}); pair.PREVOKED.clear()
    C.add("an OAuth grant revoked on another replica is refused here", pair.pair_revoked("gi-1") is True)
    FACTS.append({"kind": "pair-revoked", "os": "sess-old"}); pair.PREVOKED.clear()
    C.add("a pair-revoked fact written before this change still stops its session", pair.pair_revoked("sess-old") is True)
    pair.PREVOKED.clear(); n0 = len(FACTS)
    first = pair.pair_revoked("sess-r", here=False); pair.pair_signout("sess-r"); again = pair.pair_revoked("sess-r", here=False)
    C.add("a replay right after a sign-out reads the fact it wrote, through the cache: no second write",
          first is False and again is True and len(FACTS) == n0 + 1, (first, again, FACTS[n0:]))
    pair.PREVOKED.clear(); signin_session.REVOKED["sess-local"] = int(time.time()) + 60
    C.add("here=False reads the fact only: a session signed out on this process alone still needs its fact",
          pair.pair_revoked("sess-local") is True and pair.pair_revoked("sess-local", here=False) is False)
    del signin_session.REVOKED["sess-local"]
    cfg = config.CFG; now = int(time.time())
    def ck(**kw): return sealed_values.seal(cfg["k_session"], dict({"g": cfg["gen"], "p": keys.fid(5), "e": "ana@example.com", "hd": "example.com", "m": "a",
                                                          "x": now + 600, "s": "sess-live"}, **kw))
    pair.PREVOKED.clear()
    C.add("session_value: a live session reads as its person", signin_session.session_value(cfg, ck()) == keys.fid(5))
    C.add("session_value: a session signed out on another replica reads as nobody", signin_session.session_value(cfg, ck(s="sess-a")) is None)
    C.add("session_value: a session signed in with a code stops when its approver signed out elsewhere",
          signin_session.session_value(cfg, ck(s="sess-pp", pp=1, os="sess-a")) is None and signin_session.session_value(cfg, ck(s="sess-pp", pp=1, os="sess-live")) == keys.fid(5))
    C.add("owner_bound: the owner session behind a sealed credential, signed out on another replica, is not live",
          owned_people.owner_bound({"k": "s", "s": "sess-a", "x": now + 600, "p": keys.fid(5), "g": cfg["gen"], "m": "a"}) is False
          and owned_people.owner_bound({"k": "s", "s": "sess-live", "x": now + 600, "p": keys.fid(5), "g": cfg["gen"], "m": "a"}) is True)
    class _Busy(Exception): pass
    FakeServer.tx = staticmethod(lambda caller: (_ for _ in ()).throw(_Busy("pool busy")))
    pair.PREVOKED.clear()
    C.add("the database busy: the session reads live this time, and nothing is cached (the next request reads again)",
          pair.pair_revoked("sess-x") is False and "sess-x" not in pair.PREVOKED, dict(pair.PREVOKED))
    FakeServer.tx = staticmethod(lambda caller: (_ for _ in ()).throw(RuntimeError("db away")))
    time.sleep, _sleep = (lambda t: None), time.sleep
    C.add("the database away: sign-out reports it could not reach every replica", pair.pair_signout("sess-c") is False)
    time.sleep = _sleep
finally:
    config.CFG = _cfg0; pair.PREVOKED.clear()
    for k in ("tx", "write", "Existing"): delattr(FakeServer, k)
    FakeServer.seedkeys = type("seedkeys", (), {"OPERATOR": keys.fid(1)}); stand_in(FakeServer)

# ---- 2c. step 72: the operator is a role, not a person --------------------------------------------------------------------------
_cfg1 = config.CFG; config.CFG = cfg = conf(); now = int(time.time()); P77 = keys.fid(77)
def sd(**kw):
    """sealed session fields as callback writes them: signed in `ago` seconds ago"""
    ago = kw.pop("ago", 0); t = now - ago
    return dict({"g": cfg["gen"], "p": P77, "e": "operator@example.com", "hd": "example.com", "m": "a", "x": t + cfg["seconds"], "s": "s77"}, **kw)
C.add("77 mode_live: an allow-list cookie naming the install root is dead, whatever its address",
      signin_session.mode_live(cfg, sd(p=op), "a", op) is False and signin_session.mode_live(cfg, sd(), "a", op) is True)
_po, _ae, _ck = admit.person_of, admit.after_erase, credentials.credential_of
admit.person_of, admit.after_erase, credentials.credential_of = (lambda *a: op), (lambda p: p), (lambda *a: None)
C.add("77 admit_person: a sign-in that would be the install root is refused (allow-list mode too, defence in depth)",
      round_trip.admit_person(cfg, {"iss": "https://accounts.google.com", "sub": "111"}, "operator@example.com", "a", False) is None)
admit.person_of, admit.after_erase, credentials.credential_of = _po, _ae, _ck
C.add("77 elevated: a fresh step-up stamp on an allow-list session of me", step_up.elevated(sd(el=now + signin_attach.FRESH_SECONDS), P77) is True)
C.add("77 elevated: no stamp: a normal person", step_up.elevated(sd(), P77) is False)
C.add("77 elevated: the stamp past its time", step_up.elevated(sd(ago=signin_attach.FRESH_SECONDS + 5, el=now - 5), P77) is False)
C.add("77 elevated: a stamp longer than FRESH_SECONDS after the sign-in is refused (never renewed)",
      step_up.elevated(sd(el=now + signin_attach.FRESH_SECONDS + 60), P77) is False)
C.add("77 elevated: another person than the request's caller", step_up.elevated(sd(el=now + 60), keys.fid(78)) is False)
for nm, kw in (("an open session (m c) not invited", {"m": "c"}), ("a test person (m t)", {"m": "t", "t": keys.fid(9)}), ("a paired browser (pp)", {"pp": 1}),
               ("a bool stamp", {"el": True}), ("a text stamp", {"el": str(now + 60)})):
    d = sd(**dict({"el": now + 60}, **kw))
    C.add("77 elevated: never for %s" % nm, step_up.elevated(d, P77) is False)
C.add("77 elevated: no session fields at all (a connector token's claims, a bearer: None)", step_up.elevated(None, P77) is False
      and step_up.elevated({"p": P77, "m": None, "el": now + 60, "x": now + 3600, "gi": "g"}, P77) is False)
C.add("77 stepped_up: an auth_time of just now", step_up.stepped_up({"auth_time": now - 20}) is True)
for nm, c in (("no auth_time (prompt=login can be taken off the URL)", {}), ("an old auth_time", {"auth_time": now - step_up.STEP_AUTH_AGE - 10}),
              ("an auth_time far in the future", {"auth_time": now + 3600}), ("a text auth_time", {"auth_time": str(now)}), ("a bool", {"auth_time": True})):
    C.add("77 stepped_up: no, for %s" % nm, step_up.stepped_up(c) is False)
u = urllib.parse.urlsplit(round_trip.auth_request(cfg, "st", "nn", "v" * 43, prompt="login", max_age=0)); qa = urllib.parse.parse_qs(u.query)
C.add("77 auth_request for a step-up asks the provider to re-authenticate (prompt=login, max_age=0)", qa.get("prompt") == ["login"] and qa.get("max_age") == ["0"], qa)
qb = urllib.parse.parse_qs(urllib.parse.urlsplit(round_trip.auth_request(cfg, "st", "nn", "v" * 43)).query)
C.add("77 a plain sign-in asks no max_age", "max_age" not in qb and "prompt" not in qb, qb)
class _H:
    def __init__(s, q): s.out = None
    def send(s, st, obj=None, ctype=None, raw=None, headers=()): s.out = (st, list(headers))
h = _H(None); round_trip.start(cfg, h, {"elevate": ["1"]})
loc = next(v for k, v in h.out[1] if k == "Location"); stc = next(v for k, v in h.out[1] if k == "Set-Cookie")
stv = sealed_values.unseal(cfg["k_state"], stc.split("=", 1)[1].split(";")[0])
C.add("77 start ?elevate=1: the state carries el and the provider is asked for a fresh re-authentication",
      stv.get("el") == 1 and "prompt=login" in loc and "max_age=0" in loc, (stv, loc))
h = _H(None); round_trip.start(cfg, h, {"elevate": ["1"], "attach": ["1"]})
stv = sealed_values.unseal(cfg["k_state"], next(v for k, v in h.out[1] if k == "Set-Cookie").split("=", 1)[1].split(";")[0])
C.add("77 start ?attach=1&elevate=1: an attach, never a step-up", stv.get("a") == 1 and "el" not in stv, stv)
# the callback: the stamp only for an allow-list sign-in whose id token proves a fresh re-authentication, and only with el in the state
_pa, _cn, _sc = new_account.provider_admit, new_account.connect_next, round_trip.state_used
def cb(st_extra, mode, fresh_ok):
    def fake(cfg_, code, v, n, open_signin, attach=False, fresh=None, landing=None):
        if fresh is not None: fresh.append(fresh_ok)
        return P77, "operator@example.com", "example.com", mode, "sub77", None
    new_account.provider_admit, new_account.connect_next, round_trip.state_used = fake, (lambda *a: None), (lambda st: False)
    try:
        st = sealed_values.seal(cfg["k_state"], dict({"g": cfg["gen"], "s": "S" * 32, "v": "v", "n": "n", "cb": None, "t": int(time.time())}, **st_extra))
        class H2:
            headers = {"Cookie": "%s=%s" % (cfg["state_cookie"], st)}
            def send(s, stt, obj=None, ctype=None, raw=None, headers=()): s.out = (stt, list(headers))
        h2 = H2(); round_trip.callback(cfg, h2, {"state": ["S" * 32], "code": ["c"]})
        ck_ = next(v for k, v in h2.out[1] if k == "Set-Cookie" and v.startswith(cfg["session_cookie"] + "="))
        return sealed_values.unseal(cfg["k_session"], ck_.split("=", 1)[1].split(";")[0])
    finally: new_account.provider_admit, new_account.connect_next, round_trip.state_used = _pa, _cn, _sc
d1 = cb({"el": 1}, "a", True)
C.add("77 callback: el state + allow-list + fresh auth_time -> the session carries el = sign-in + FRESH_SECONDS, and is elevated",
      isinstance(d1.get("el"), int) and d1["el"] - (d1["x"] - cfg["seconds"]) == signin_attach.FRESH_SECONDS and step_up.elevated(d1, P77) is True, d1)
C.add("77 callback: el state but no fresh re-authentication -> a plain session (no el)", "el" not in cb({"el": 1}, "a", False))
C.add("77 callback: el state for an open sign-in -> no el", "el" not in cb({"el": 1}, "c", True))
C.add("77 callback: no el in the state (a plain sign-in, the provider happened to be fresh) -> no el", "el" not in cb({}, "a", True))
# C17 kind_ok: an allow-list sign-in joins an open person only when that person is on the operator's invite list
_listed = admit.listed
admit.listed = lambda a, u: a == "listed@gmail.com"
_rh = step_up.role_holder
step_up.role_holder = lambda p: p == P77
C.add("77 kind_ok: the same kind, as before", step_up.kind_ok({"m": "a"}, "a") and step_up.kind_ok({"m": "c", "e": "x@gmail.com"}, "c"))
C.add("77 kind_ok: an allow-list sign-in to an open person on the invite list", step_up.kind_ok({"m": "c", "e": "listed@gmail.com", "u": "1", "p": P77}, "a") is True)
C.add("77 kind_ok: not to a listed open person outside the operator's group (security condition 2)",
      step_up.kind_ok({"m": "c", "e": "listed@gmail.com", "u": "1", "p": "someone-else"}, "a") is False)
C.add("77 kind_ok: not to an open person off the list", step_up.kind_ok({"m": "c", "e": "other@gmail.com", "u": "2"}, "a") is False)
C.add("77 kind_ok: never an open sign-in to an allow-list person, nor to a test person",
      step_up.kind_ok({"m": "a", "e": "listed@gmail.com"}, "c") is False and step_up.kind_ok({"m": "t", "e": "listed@gmail.com"}, "a") is False)
w77 = {"s": sealed_values.seal(signin_attach.k_attach(cfg), {"e": "operator@example.com"}), "m": "a", "k": "k" * 64}
C.add("77 attach_seen: the listed open person, freshly signed in, may add its allow-list sign-in",
      signin_attach.attach_seen(cfg, w77, P77, {"m": "c", "e": "listed@gmail.com", "u": "1", "p": P77, "x": now + cfg["seconds"]}) == {"e": "operator@example.com", "k": "k" * 64, "m": "a"})
C.add("77 attach_seen: an open person off the list: attach_kind",
      signin_attach.attach_seen(cfg, w77, P77, {"m": "c", "e": "other@gmail.com", "u": "2", "x": now + cfg["seconds"]}) == {"status": 403, "error": "attach_kind"})
C.add("77 attach_seen: the listed person, signed in long ago: fresh_required",
      signin_attach.attach_seen(cfg, w77, P77, {"m": "c", "e": "listed@gmail.com", "u": "1", "p": P77, "x": now + cfg["seconds"] - 3600}) == {"status": 403, "error": "fresh_required"})
C.add("77 attach_seen: never to the install root", signin_attach.attach_seen(cfg, w77, op, {"m": "a", "x": now + cfg["seconds"]}) == {"status": 403, "error": "attach_operator"})
# step 72.3: an open person the operator invited who holds its role steps up the same way; nobody else of mode "c" does
admit.listed = lambda a, u: a == "listed@gmail.com" or u == "sub-listed"
step_up.role_holder = lambda p: p in (P77, keys.fid(80))
def so(p=P77, e="listed@gmail.com", u="sub77", **kw):
    return sd(**dict({"p": p, "e": e, "u": u, "m": "c", "hd": "", "el": now + signin_attach.FRESH_SECONDS}, **kw))
C.add("723 elevated: an open person, invited and a member of the operator's group, freshly stepped up", step_up.elevated(so(), P77) is True)
C.add("723 elevated: invited by subject alone, a member", step_up.elevated(so(p=keys.fid(80), e="else@gmail.com", u="sub-listed"), keys.fid(80)) is True)
C.add("723 elevated: invited but not a member of the operator's group: refused", step_up.elevated(so(p=keys.fid(79)), keys.fid(79)) is False)
C.add("723 elevated: a member but not on the invite list (a self-signed-up person): refused",
      step_up.elevated(so(e="self@gmail.com", u="sub-self"), P77) is False)
C.add("723 elevated: an open session with no address or subject: refused", step_up.elevated(so(e=None, u=None), P77) is False)
C.add("723 elevated: an open stamp past its time (stale): refused", step_up.elevated(so(ago=signin_attach.FRESH_SECONDS + 5, el=now - 5), P77) is False)
C.add("723 elevated: an open stamp longer than FRESH_SECONDS after its sign-in (renewed by hand): refused",
      step_up.elevated(so(el=now + signin_attach.FRESH_SECONDS + 60), P77) is False)
C.add("723 elevated: an open session with no stamp: a normal person", step_up.elevated(so(el=None), P77) is False)
C.add("723 elevated: an open stamp naming another person than the caller: refused", step_up.elevated(so(), keys.fid(80)) is False)
for nm, kw in (("an open test person", {"t": keys.fid(9)}), ("an open paired browser", {"pp": 1}), ("an open bool stamp", {"el": True})):
    C.add("723 elevated: never for %s" % nm, step_up.elevated(so(**kw), P77) is False)
C.add("723 elevated: never for an MCP connector token (its claims, even with a stamp and an open mode; and None as a bearer)",
      step_up.elevated({"p": P77, "m": "c", "e": "listed@gmail.com", "u": "sub77", "el": now + 60, "gi": "g"}, P77) is False
      and step_up.elevated(None, P77) is False)
C.add("723 elevated: never the install root, even invited and with a stamp (role_holder refuses the root before the database)",
      step_up.elevated(so(p=op), op) is False and _rh(op) is False)
_seen = []
admit.listed = lambda a, u: _seen.append(1) or True
step_up.elevated(so(el=None), P77); step_up.elevated(so(ago=signin_attach.FRESH_SECONDS + 5, el=now - 5), P77)
C.add("723 elevated: the invite list is read only for a live stamp (a plain open request costs no read)", _seen == [], _seen)
admit.listed = lambda a, u: a == "listed@gmail.com" or u == "sub-listed"
def cbo(person, addr, fresh_ok, st_extra=None):
    def fake(cfg_, code, v, n, open_signin, attach=False, fresh=None, landing=None):
        if fresh is not None: fresh.append(fresh_ok)
        return person, addr, "", "c", "sub-" + addr.split("@")[0], None
    new_account.provider_admit, new_account.connect_next, round_trip.state_used = fake, (lambda *a: None), (lambda st: False)
    try:
        st = sealed_values.seal(cfg["k_state"], dict({"g": cfg["gen"], "s": "S" * 32, "v": "v", "n": "n", "cb": None, "t": int(time.time())}, **({"el": 1} if st_extra is None else st_extra)))
        class H2:
            headers = {"Cookie": "%s=%s" % (cfg["state_cookie"], st)}
            def send(s, stt, obj=None, ctype=None, raw=None, headers=()): s.out = (stt, list(headers))
        h2 = H2(); round_trip.callback(cfg, h2, {"state": ["S" * 32], "code": ["c"]})
        ck_ = next(v for k, v in h2.out[1] if k == "Set-Cookie" and v.startswith(cfg["session_cookie"] + "="))
        return sealed_values.unseal(cfg["k_session"], ck_.split("=", 1)[1].split(";")[0])
    finally: new_account.provider_admit, new_account.connect_next, round_trip.state_used = _pa, _cn, _sc
d3 = cbo(P77, "listed@gmail.com", True)
C.add("723 callback: an invited open member stepping up with a fresh re-authentication -> el, and elevated",
      isinstance(d3.get("el"), int) and d3.get("m") == "c" and step_up.elevated(d3, P77) is True, d3)
C.add("723 callback: the same, without a fresh re-authentication (stale auth) -> no el", "el" not in cbo(P77, "listed@gmail.com", False))
C.add("723 callback: invited but not a member -> no el", "el" not in cbo(keys.fid(79), "listed@gmail.com", True))
C.add("723 callback: a member not invited -> no el", "el" not in cbo(P77, "self@gmail.com", True))
C.add("723 callback: no el asked in the state -> no el", "el" not in cbo(P77, "listed@gmail.com", True, {}))
admit.listed = _listed; step_up.role_holder = _rh; config.CFG = _cfg1


if not os.environ.get("BRAIN_DSN"):
    print("no BRAIN_DSN: the HTTP flow did not run (offline part only; not a pass of the flow)")
    C.done("signin (offline)")

# ---- 3. the flow over HTTP -----------------------------------------------------------------------------------------------------
def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


GPORT, APORT = free(), free()
ORIGIN = "http://127.0.0.1:%d" % APORT
CID = BASE["BRAIN_GOOGLE_CLIENT_ID"]
NEXT = []          # the claims the fake token door answers next
SEEN = []          # what it was sent


class Google(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        f = dict(urllib.parse.parse_qsl(s.rfile.read(int(s.headers["Content-Length"])).decode())); SEEN.append(f)
        c = NEXT.pop(0) if NEXT else {}
        idt = "e30." + base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode() + ".sig"
        b = json.dumps({"access_token": "at", "id_token": idt}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GPORT), Google).serve_forever, daemon=True).start()
env = dict(os.environ, API_PORT=str(APORT), BRAIN_OPERATOR=op, BRAIN_GOOGLE_CLIENT_ID=CID, BRAIN_GOOGLE_SECRET_FILE=SECRET,
           BRAIN_GOOGLE_ALLOW="operator@example.com,ana@example.com", BRAIN_GOOGLE_HD="example.com", BRAIN_GOOGLE_OPERATOR="operator@example.com",
           PANEL_ORIGIN=ORIGIN, BRAIN_GOOGLE_TEST="1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:%d/token" % GPORT, WEBAPP_PORT="0")
env.pop("DEV_MOCK_SIGNIN", None)
log = open(os.path.join(TMP, "api.log"), "w")
proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=env, stdout=log, stderr=subprocess.STDOUT)
for _ in range(100):
    try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
    except OSError: time.sleep(0.1)


def req(m, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", APORT, timeout=15)
    c.request(m, path, body=body, headers=headers or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = b.decode(errors="replace")
    return r.status, j, hs


def hget(hs, name): return [v for k, v in hs if k.lower() == name.lower()]


def jar(hs):
    return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for v in hget(hs, "Set-Cookie")}


def begin(cb=None):
    st, _, hs = req("GET", "/api/auth/signin/google" + ("?callbackUrl=" + urllib.parse.quote(cb, safe="") if cb else ""))
    loc = urllib.parse.urlsplit(hget(hs, "Location")[0]); q = dict(urllib.parse.parse_qsl(loc.query))
    return st, q, jar(hs)["brain-signin"], hs


def claims(nonce, **kw):
    c = {"iss": "https://accounts.google.com", "aud": CID, "sub": "g-operator", "email": "operator@example.com", "email_verified": True, "hd": "example.com",
         "nonce": nonce, "exp": int(time.time()) + 600}
    c.update(kw); return {k: v for k, v in c.items() if v is not None}


def finish(q, state_cookie, cl, state=None, code="c0de"):
    NEXT[:] = [cl]
    return req("GET", "/api/auth/callback/google?state=%s&code=%s" % (urllib.parse.quote(state or q["state"]), code), {"Cookie": "brain-signin=" + state_cookie})


def signed_in(**kw):
    st, q, sc, _ = begin()
    s, _, hs = finish(q, sc, claims(q["nonce"], **kw))
    return s, jar(hs).get("brain-session"), hs


try:
    st, j, hs = req("GET", "/api/auth/providers")
    C.add("providers: google only, on this origin", st == 200 and list(j) == ["google"] and j["google"]["signinUrl"] == ORIGIN + "/api/auth/signin/google", j)
    C.add("own answers: CSP frame-ancestors none, X-Frame-Options DENY", "frame-ancestors 'none'" in " ".join(hget(hs, "Content-Security-Policy")) and hget(hs, "X-Frame-Options") == ["DENY"])
    C.add("providers: POST -> 405", req("POST", "/api/auth/providers", {"Content-Length": "0"})[0] == 405)
    st, q, sc, hs = begin("/panel/deep?x=1")
    C.add("start: 302 to Google's own auth door", st == 302 and hget(hs, "Location")[0].startswith(config.AUTH_URL + "?"))
    C.add("start: code flow, PKCE S256, state, nonce, our callback, hd hint", q.get("response_type") == "code" and q.get("code_challenge_method") == "S256"
          and q.get("state") and q.get("nonce") and q.get("redirect_uri") == ORIGIN + "/api/auth/callback/google" and q.get("hd") == "example.com" and q.get("client_id") == CID, q)
    C.add("start: state cookie HttpOnly, SameSite=Lax, 600 s", any("brain-signin=" in v and "HttpOnly" in v and "SameSite=Lax" in v and "Max-Age=600" in v for v in hget(hs, "Set-Cookie")))
    s, j, hs = finish(q, sc, claims(q["nonce"]))
    sess = jar(hs).get("brain-session")
    C.add("callback: the operator lands on his deep link", s == 302 and hget(hs, "Location") == [ORIGIN + "/panel/deep?x=1"], (s, hget(hs, "Location")))
    C.add("callback: session cookie HttpOnly, SameSite=Strict", any(v.startswith("brain-session=") and "HttpOnly" in v and "SameSite=Strict" in v for v in hget(hs, "Set-Cookie")))
    C.add("callback: the token door got the client secret and the PKCE verifier", SEEN and SEEN[-1].get("client_secret") == "s3cret-for-test"
          and base64.urlsafe_b64encode(hashlib.sha256(SEEN[-1]["code_verifier"].encode()).digest()).rstrip(b"=").decode() == q["code_challenge"])
    s2, j2, _ = finish(q, sc, claims(q["nonce"]))
    C.add("callback: a state is used once", s2 == 403)
    CK = {"Cookie": "brain-session=" + (sess or "")}
    st, j, _ = req("GET", "/v1/whoami", CK)
    C.add("cookie: /v1/whoami is the operator", st == 200 and j.get("caller") == op, (st, j))
    tok = caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op, 600)
    st, j, _ = req("GET", "/v1/whoami", {"Authorization": "Bearer " + tok})
    C.add("bearer tokens work as before", st == 200 and j.get("caller") == op)
    C.add("no cookie, no token: 401", req("GET", "/v1/whoami")[0] == 401)
    C.add("a forged cookie: 401", req("GET", "/v1/whoami", {"Cookie": "brain-session=" + (sess or "x")[:-3] + "AAA"})[0] == 401)
    C.add("an Authorization header that is not Bearer: the cookie is not read (401)", req("GET", "/v1/whoami", dict(CK, Authorization="Basic eA=="))[0] == 401)
    C.add("cookie on /mcp: not a way in (401)", req("POST", "/mcp", dict(CK, **{"Content-Type": "application/json", "Origin": ORIGIN}),
                                                 json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))[0] == 401)
    nb = json.dumps({"body": {"kind": "Note", "text": "signin test"}})
    W = dict(CK, **{"Content-Type": "application/json"})
    C.add("cookie write, no Origin: 403", req("POST", "/v1/node", W, nb)[0] == 403)
    C.add("cookie write, Origin null: 403", req("POST", "/v1/node", dict(W, Origin="null"), nb)[0] == 403)
    C.add("cookie write, another origin: 403", req("POST", "/v1/node", dict(W, Origin="https://evil.example"), nb)[0] == 403)
    C.add("cookie write, cross-site: 403", req("POST", "/v1/node", dict(W, Origin=ORIGIN, **{"Sec-Fetch-Site": "cross-site"}), nb)[0] == 403)
    st, j, _ = req("POST", "/v1/node", dict(W, Origin=ORIGIN, **{"Sec-Fetch-Site": "same-origin"}), nb)
    C.add("cookie write from this site: 201", st == 201 and j.get("id"), (st, j))
    nid = j.get("id") if isinstance(j, dict) else None
    st, j, _ = req("POST", "/v1/vouch", dict(W, Origin=ORIGIN), json.dumps({"node": nid, "rev": 1}))
    C.add("cookie: vouch refused (agent «browser»)", st == 403 and "browser" in str(j), (st, j))
    st, j, _ = req("POST", "/v1/fact", dict(W, Origin=ORIGIN), json.dumps({"node": nid, "body": {"meter": "m", "limit": 5}, "source": "t"}))
    C.add("cookie: a limit refused", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/link", dict(W, Origin=ORIGIN), json.dumps({"src": "00000000-0000-0000-0000-000000000001", "dst": nid, "kind": 110}))
    C.add("cookie: landing on «all» refused", st == 403, (st, j))
    # ---- private bytes under the session (1 Dec): an <img> on this site shows the person's own private bytes
    def put_bytes(tk, raw, ctype):
        b = json.dumps({"content": base64.b64encode(raw).decode(), "content_type": ctype})
        st, j, _ = req("POST", "/v1/bytes", {"Authorization": "Bearer " + tk, "Content-Type": "application/json"}, b)
        return j.get("id") if st == 201 and isinstance(j, dict) else None
    PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(document.domain)</script></svg>'
    HTM = b"<html><body><script>fetch('/v1/whoami')</script></body></html>"
    bp, bs, bh = put_bytes(tok, PNG, "image/png"), put_bytes(tok, SVG, "image/svg+xml"), put_bytes(tok, HTM, "text/html")
    SO = dict(CK, **{"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Dest": "image"})
    def get_b(nid, hd): return req("GET", "/v1/bytes/%s" % nid, hd)
    C.add("bytes: three private nodes written by the operator's own key", bool(bp and bs and bh), (bp, bs, bh))
    st, b, th = get_b(bp, {"Authorization": "Bearer " + tok})
    base = (hget(th, "Content-Security-Policy") or [""])[0]
    C.add("bytes: the Bearer path unchanged (200, image/png, its CSP allows scripts, no attachment)",
          st == 200 and hget(th, "Content-Type") == ["image/png"] and base.endswith(" allow-scripts") and not hget(th, "Content-Disposition"), (st, th))
    one = base.split()[0] if base else "?"
    st, b, hs = get_b(bp, SO)
    C.add("bytes: own private PNG under the session, same-origin: 200 inline image/png, scripts off, nosniff, no cookie set",
          st == 200 and b == PNG.decode(errors="replace") and hget(hs, "Content-Type") == ["image/png"] and not hget(hs, "Content-Disposition")
          and hget(hs, "Content-Security-Policy")[:1] == [one] and hget(hs, "X-Content-Type-Options") == ["nosniff"] and not hget(hs, "Set-Cookie"), (st, hs))
    for nm, nid in (("SVG", bs), ("HTML", bh)):
        st, b, hs = get_b(nid, SO)
        C.add("bytes: own private %s under the session: a download (attachment, application/octet-stream), scripts off" % nm,
              st == 200 and hget(hs, "Content-Disposition") == ["attachment"] and hget(hs, "Content-Type") == ["application/octet-stream"]
              and hget(hs, "Content-Security-Policy")[:1] == [one] and not any("allow-scripts" in v for v in hget(hs, "Content-Security-Policy")), (st, hs))
    C.add("bytes: the same PNG with the cookie but cross-site: 404 (read as «all»)", get_b(bp, dict(CK, **{"Sec-Fetch-Site": "cross-site"}))[0] == 404)
    C.add("bytes: with the cookie and no Sec-Fetch-Site: 404 (read as «all»)", get_b(bp, CK)[0] == 404)
    C.add("bytes: same-origin, no cookie: 404 (read as «all»)", get_b(bp, {"Sec-Fetch-Site": "same-origin"})[0] == 404)
    st, b, hs = get_b(bp, SO)
    C.add("bytes: a person's own read is private, no-store", hget(hs, "Cache-Control") == ["private, no-store"], hget(hs, "Cache-Control"))
    for fs in ("same-site", "none"):
        C.add("bytes: with the cookie and Sec-Fetch-Site %s: 404 (read as «all»)" % fs, get_b(bp, dict(CK, **{"Sec-Fetch-Site": fs}))[0] == 404)
    bu = put_bytes(tok, PNG, "IMAGE/PNG; x=1")
    st, b, hs = get_b(bu, SO)
    C.add("bytes: a stored type with case and parameters goes out as the canonical image/png only", st == 200 and hget(hs, "Content-Type") == ["image/png"], (bu, st, hget(hs, "Content-Type")))
    bm = put_bytes(tok, SVG, "image/png, text/html")
    st, b, hs = get_b(bm, SO)
    C.add("bytes: «image/png, text/html» is not a raster type: a download", st == 200 and hget(hs, "Content-Disposition") == ["attachment"], (st, hs))
    other = caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), keys.fid(2), 600)
    bo = put_bytes(other, PNG, "image/png")
    C.add("bytes: someone else's private PNG under my session: 404", bool(bo) and get_b(bo, SO)[0] == 404, bo)
    st, j, _ = req("GET", "/v1/whoami", dict(CK, **{"Transfer-Encoding": "chunked"}))
    C.add("cookie request with Transfer-Encoding: 400", st == 400, (st, j))
    raw = ("POST /v1/node HTTP/1.1\r\nHost: x\r\nCookie: brain-session=%s\r\nOrigin: %s\r\nContent-Type: application/json\r\n"
           "Content-Length: %d\r\nContent-Length: 2\r\n\r\n%s" % (sess, ORIGIN, len(nb), nb)).encode()
    x = socket.create_connection(("127.0.0.1", APORT), 5); x.sendall(raw); got = x.recv(4096).decode(errors="replace"); x.close()
    C.add("cookie request with two Content-Length: 400", got.startswith("HTTP/1.0 400") or got.startswith("HTTP/1.1 400"), got[:40])
    raw = ("GET /v1/whoami HTTP/1.1\r\nHost: x\r\nCookie: brain-session=%s\r\nContent-Length : 0\r\n\r\n" % sess).encode()
    x = socket.create_connection(("127.0.0.1", APORT), 5); x.sendall(raw); got = x.recv(4096).decode(errors="replace"); x.close()
    C.add("cookie request, a header name with a space: 400", " 400 " in got.split("\r\n")[0], got[:40])
    # refusals at the callback
    for name, kw in [("wrong nonce", {"nonce": "x"}), ("wrong aud", {"aud": "other"}), ("aud as a list", {"aud": [CID]}), ("iss elsewhere", {"iss": "https://evil"}),
                     ("expired", {"exp": int(time.time()) - 120}), ("exp a string", {"exp": "9999999999"}), ("exp true", {"exp": True}),
                     ("email_verified a string", {"email_verified": "true"}), ("email_verified missing", {"email_verified": None}),
                     ("no hd (personal account)", {"hd": None}), ("hd another domain", {"hd": "gmail.com"}), ("address not allowed", {"email": "bob@example.com"}),
                     ("no sub", {"sub": None})]:
        st, q, sc, _ = begin()
        if name == "wrong nonce": kw = {"nonce": q["nonce"] + "x"}
        C.add("callback refused: " + name, finish(q, sc, claims(q["nonce"], **kw) if name != "wrong nonce" else claims(kw["nonce"]))[0] == 403)
    st, q, sc, _ = begin()
    C.add("callback refused: wrong state", finish(q, sc, claims(q["nonce"]), state="nope")[0] == 403)
    C.add("callback refused: no state cookie", req("GET", "/api/auth/callback/google?state=%s&code=c" % q["state"])[0] == 403)
    st, q, sc, _ = begin()
    C.add("callback refused: ?error", req("GET", "/api/auth/callback/google?state=%s&code=c&error=access_denied" % q["state"], {"Cookie": "brain-signin=" + sc})[0] == 403)
    st, q, sc, _ = begin("//evil.com")
    s, j, hs = finish(q, sc, claims(q["nonce"]))
    C.add("an open-redirect callbackUrl lands on /panel", s == 302 and hget(hs, "Location") == [ORIGIN + "/panel"], hget(hs, "Location"))
    # a person
    s, ana, hs = signed_in(email="ana@example.com", sub="g-ana")
    want = str(uuid.uuid5(config.PERSON_NS, op + ":g-ana"))
    st, j, _ = req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana})
    C.add("a person: signed in as the id of its subject, its own node made", s == 302 and st == 200 and j.get("caller") == want and j.get("node"), (s, st, j))
    s, ana2, _ = signed_in(email="ana@example.com", sub="g-ana")
    C.add("a person's second sign-in: the same person, no second node", s == 302 and req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana2})[1].get("caller") == want)
    st, j, _ = req("GET", "/v1/node/" + nid, {"Cookie": "brain-session=%s" % ana})
    C.add("a person does not see the operator's note (404)", st == 404, st)
    s, imp, _ = signed_in(email="ana@example.com", sub="g-operator")
    C.add("the operator's subject on another address is not the operator", req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % imp})[1].get("caller") != op)
    # sign-out
    C.add("sign-out without Origin: 403", req("POST", "/api/auth/signout", dict(CK, **{"Content-Length": "0"}))[0] == 403)
    st, j, hs = req("POST", "/api/auth/signout", dict(CK, Origin=ORIGIN, **{"Content-Length": "0"}))
    C.add("sign-out: 200, cookie dropped", st == 200 and any(v.startswith("brain-session=;") and "Max-Age=0" in v for v in hget(hs, "Set-Cookie")), (st, hget(hs, "Set-Cookie")))
    C.add("a signed-out cookie: 401", req("GET", "/v1/whoami", CK)[0] == 401)
    C.add("sign-out: GET -> 405", req("GET", "/api/auth/signout")[0] == 405)
finally:
    proc.terminate(); proc.wait(5); log.close()
    # the restart: a new process, a new generation; the person's session ends
    proc = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=env, stdout=open(os.devnull, "w"), stderr=subprocess.STDOUT)
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
        except OSError: time.sleep(0.1)
    try: C.add("a restart (no key file) ends every session", req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana})[0] == 401)
    finally: proc.terminate(); proc.wait(5)

# ---- 4. open sign-in over HTTP: a second brain-api with BRAIN_OPEN_SIGNIN=1 and a session key file ------------
EPOCH_KEY = os.path.join(TMP, "session.key"); open(EPOCH_KEY, "wb").write(os.urandom(32))
cenv = dict(env, BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_NODES="10", BRAIN_OPEN_RATE_ADDRESS="3", BRAIN_OPEN_RATE_MINUTE="4",
            BRAIN_OPEN_WRITES_DAY="25", BRAIN_OPEN_WRITES_MINUTE="1000", BRAIN_OPEN_BODY_CAP="8192", BRAIN_OPEN_BUDGET="limit",
            BRAIN_SESSION_KEY_FILE=EPOCH_KEY, BRAIN_SESSION_EPOCH="c1")


def up(e):
    p = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=e, stdout=open(os.path.join(TMP, "api-c.log"), "a"), stderr=subprocess.STDOUT)
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", APORT), 0.2).close(); break
        except OSError: time.sleep(0.1)
    return p


def opn(email, sub, **kw):
    return signed_in(email=email, sub=sub, hd=None, **kw)


RUN = uuid.uuid4().hex[:8]   # fresh Google subjects each run (the stand database keeps persons between runs)
# ---- 4b. two replicas, one database, one session key: a sign-out on A stops the cookie on B -----------------------------------
BPORT = free()


def req_b(m, path, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", BPORT, timeout=15)
    c.request(m, path, headers=headers or {}); r = c.getresponse(); r.read(); c.close()
    return r.status


proc = up(cenv)
procb = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=dict(cenv, API_PORT=str(BPORT)),
                         stdout=open(TMP + "/api-b.log", "a"), stderr=subprocess.STDOUT)
for _ in range(100):
    try: socket.create_connection(("127.0.0.1", BPORT), 0.2).close(); break
    except OSError: time.sleep(0.1)
try:
    _, keep, _ = signed_in()
    _, gone, _ = signed_in()
    C.add("two replicas: a cookie from A is good on B", req_b("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % keep}) == 200)
    st = req("POST", "/api/auth/signout", {"Cookie": "brain-session=%s" % gone, "Origin": ORIGIN, "Content-Length": "0"})[0]
    C.add("two replicas: signed out on A (200)", st == 200, st)
    C.add("two replicas: the signed-out cookie is refused on B", req_b("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % gone}) == 401)
    C.add("two replicas: the other session still works on B", req_b("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % keep}) == 200)
finally:
    proc.terminate(); proc.wait(5); procb.terminate(); procb.wait(5)

proc = up(cenv)
try:
    st, q, sc, hs = begin()
    C.add("open sign-in: no hd hint at Google (personal accounts can choose)", "hd" not in q, q)
    s, op_c, _ = signed_in()
    C.add("open sign-in: the operator still signs in as the operator", s == 302 and req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % op_c})[1].get("caller") == op)
    def ana_in(): return signed_in(email="ana@example.com", sub="g-ana")
    def own_group(p): return keys.key_id(p, "account-group:" + p)   # the private group sign-in writes for a person, at its own key
    s, ana_c, _ = ana_in()
    aw = req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana_c})[1]
    ag = own_group(want)
    C.add("an allow-list person keeps its subject's id and is a member of exactly its own private group",
          aw.get("caller") == want and [g.get("id") for g in aw.get("groups") or []] == [ag], aw)
    def members():   # member links into that group, read as the person (the HTTP answers list no link kind below 100)
        import psycopg
        with psycopg.connect(os.environ["BRAIN_DSN"]) as db, db.transaction():
            db.execute("SELECT set_config('core.caller', %s, true)", (want,))
            return db.execute("SELECT count(*) FROM link WHERE dst = %s AND kind = 1", (ag,)).fetchone()[0]
    before = members()
    s, ana_c2, _ = ana_in()
    aw2 = req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana_c2})[1]
    after = members()
    C.add("an allow-list person: a second sign-in adds no group and no member link",
          s == 302 and [g.get("id") for g in aw2.get("groups") or []] == [ag] and before == 1 and after == 1, (s, aw2.get("groups"), before, after))
    ow = req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % op_c})[1]
    og = own_group(op)
    C.add("the operator signs in with no private group of its own", ow.get("caller") == op and og not in [g.get("id") for g in ow.get("groups") or []]
          and req("GET", "/v1/node/" + og, {"Cookie": "brain-session=%s" % op_c})[0] == 404, (ow.get("groups"), og))
    s, A, _ = opn("alice.%s@gmail.com" % RUN, "g-a-" + RUN)
    pa_id = admit.open_id(op, "g-a-" + RUN)
    AK = {"Cookie": "brain-session=%s" % A}
    st, j, _ = req("GET", "/v1/whoami", AK)
    gid = keys.key_id(pa_id, "account-group:" + pa_id)
    C.add("open person A: a personal account signs in as the person of its subject", s == 302 and st == 200 and j.get("caller") == pa_id and j.get("node"), (s, st, j))
    C.add("open person A: member of exactly its own private group account-group:<person>", [g.get("id") for g in j.get("groups") or []] == [gid], j.get("groups"))
    st, g, _ = req("GET", "/v1/node/" + gid, AK)
    C.add("open person A: its group is a Group it may change", st == 200 and json.loads(g["body"]).get("kind") == "Group" and g.get("can_change"), (st, g))
    # the Person's name and picture: written at sign-in as the Person, changed when Google's change
    PIC1, PIC2 = "https://lh3.googleusercontent.com/a/p1-%s=s96-c" % RUN, "https://lh3.googleusercontent.com/a/p2-%s=s96-c" % RUN
    def person_body(pid, ck):
        st, n, _ = req("GET", "/v1/node/" + pid, {"Cookie": "brain-session=%s" % ck}); return (json.loads(n["body"]), n["rev"], n.get("by")) if st == 200 else (None, None, None)
    s, N1, _ = opn("nia.%s@example.org" % RUN, "g-n-" + RUN, name="Nia Okafor", picture=PIC1)
    pn_id = admit.open_id(op, "g-n-" + RUN); nb1, nr1, nby = person_body(pn_id, N1)
    C.add("profile over HTTP: an open person's first sign-in writes its name and picture on its Person node, as itself",
          s == 302 and nb1 == {"kind": "Person", "name": "Nia Okafor", "picture": PIC1} and nby == pn_id, (s, nb1, nby))
    s, N2, _ = opn("nia.%s@example.org" % RUN, "g-n-" + RUN, name="Nia Okafor", picture=PIC1); nb2, nr2, _ = person_body(pn_id, N2)
    C.add("profile over HTTP: the same name and picture again: the node is not edited", s == 302 and nb2 == nb1 and nr2 == nr1, (nr1, nr2))
    s, N3, _ = opn("nia.%s@example.org" % RUN, "g-n-" + RUN, name="Nia O.", picture=PIC2); nb3, nr3, _ = person_body(pn_id, N3)
    C.add("profile over HTTP: a new name and picture from Google change the node, one revision",
          s == 302 and nb3 == {"kind": "Person", "name": "Nia O.", "picture": PIC2} and nr3 == nr1 + 1, (nb3, nr1, nr3))
    s, N4, _ = opn("nia.%s@example.org" % RUN, "g-n-" + RUN, name="Nia O.", picture="https://evil.example/x.png"); nb4, nr4, _ = person_body(pn_id, N4)
    C.add("profile over HTTP: a picture off Google's image host is not written; the sign-in still answers 302", s == 302 and nb4 == nb3 and nr4 == nr3, (s, nb4))
    s, _, _ = opn("nobody.%s@example.com" % RUN, "g-x-" + RUN, name="Not Admitted", picture=PIC1)
    C.add("profile over HTTP: a refused account writes nothing (no Person node)", s == 403 and req("GET", "/v1/node/" + admit.open_id(op, "g-x-" + RUN), {"Cookie": "brain-session=%s" % op_c})[0] == 404, s)
    s, A2, _ = signed_in(email="ana@example.com", sub="g-ana", name="Ana Vexa %s" % RUN, picture=PIC1); ab, _, _ = person_body(want, A2)
    C.add("profile over HTTP: an allow-list person's name and picture, on its own Person node", s == 302 and ab and ab.get("name") == "Ana Vexa %s" % RUN and ab.get("picture") == PIC1, ab)
    s, O2, _ = signed_in(name="Operator %s" % RUN, picture=PIC2); ob, _, _ = person_body(op, O2)
    C.add("profile over HTTP: the operator's own Person node gets its name and picture too", s == 302 and ob and ob.get("name") == "Operator %s" % RUN and ob.get("picture") == PIC2, ob)
    bid = keys.key_id(op, "node-budget:" + pa_id)
    st, pn, _ = req("GET", "/v1/node/" + bid, AK)
    C.add("open person A: its node budget, made by the operator: meter nodes, limit 10, none used",
          st == 200 and pn.get("meter") == [{"key": "nodes", "used": 0, "limit": 10}] and pn.get("by") in (op, None), (st, pn.get("meter"), pn.get("by")))
    AW = dict(AK, **{"Content-Type": "application/json", "Origin": ORIGIN})
    st, j, _ = req("POST", "/v1/node", AW, json.dumps({"body": {"kind": "Note", "text": "A's private note"}}))
    a_note = j.get("id")
    C.add("open person A writes its own note", st == 201 and a_note, (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": gid, "dst": a_note, "kind": "see"}))
    C.add("open person A shares its note with its own group", st == 201, (st, j))
    # an open person shares, joins and files only within its own (itself and its own group)
    ALL_ = "00000000-0000-0000-0000-000000000001"; OG = keys.key_id(op, "operator:group")
    OW = {"Cookie": "brain-session=%s" % op_c, "Content-Type": "application/json", "Origin": ORIGIN}
    def grants_on(n, who=None):   # live see/change links on n, read as A (it may change n, so every grant on it is readable)
        import psycopg
        with psycopg.connect(os.environ["BRAIN_DSN"]) as db, db.transaction():
            db.execute("SELECT set_config('core.caller', %s, true)", (who or pa_id,))
            return sorted(str(r[0]) for r in db.execute("SELECT src FROM link WHERE dst = %s AND kind IN (2, 3, 5)", (n,)).fetchall())
    st, j, _ = req("POST", "/v1/node", AW, json.dumps({"body": {"kind": "Group", "name": "nobody else"}})); ga = j.get("id")
    C.add("open person A writes a group of its own", st == 201 and ga, (st, j))
    before = grants_on(a_note)
    for hn, h in [("the operator", op), ("an allow-list person", want), ("the operator group", OG), ("a group it made with no one in it", ga), ("«all»", ALL_)]:
        for kn in ("see", "change"):
            st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": h, "dst": a_note, "kind": kn}))
            C.add("open person A may not grant %s %s on its node (403)" % (hn, kn), st == 403, (st, j))
    C.add("open person A: after the refusals no grant on its node was written", grants_on(a_note) == before, (before, grants_on(a_note)))
    st, j, _ = req("POST", "/v1/batch", AW, json.dumps({"ops": [{"op": "node", "key": "probe-" + RUN, "body": {"kind": "Note", "text": "pushed"}, "as": "n"},
                                                                {"op": "link", "src": op, "dst": "n", "kind": "see"}]}))
    C.add("open person A: a batch that writes a node and grants it to the operator is refused whole (403, no node)",
          st == 403 and req("GET", "/v1/node/" + keys.key_id(pa_id, "probe-" + RUN), AK)[0] == 404, (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": op, "dst": ga, "kind": "member"}))
    C.add("open person A may not make the operator a member of its group (403 or 404)", st in (403, 404), (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": gid, "dst": ga, "kind": "member"}))
    C.add("open person A: its own group joins its other group (still allowed)", st == 201, (st, j))
    st, j, _ = req("POST", "/v1/node", OW, json.dumps({"body": {"kind": "Collection", "name": "operator's"}})); oc = j.get("id")
    st2, j2, _ = req("POST", "/v1/link", OW, json.dumps({"src": pa_id, "dst": oc, "kind": "change"}))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": a_note, "dst": oc, "kind": "in"}))
    C.add("open person A may not file its node in a collection the operator sees, though A may change it (403)", st2 == 201 and st == 403, (st2, st, j))
    st, j, _ = req("POST", "/v1/node", AW, json.dumps({"body": {"kind": "Collection", "name": "mine"}})); ca = j.get("id")
    st2, j2, _ = req("POST", "/v1/link", AW, json.dumps({"src": gid, "dst": ca, "kind": "see"}))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": a_note, "dst": ca, "kind": "in"}))
    C.add("open person A files its node in its own collection its own group sees (still allowed)", st2 == 201 and st == 201, (st2, j2, st, j))
    st, j, _ = req("POST", "/v1/node", AW, json.dumps({"key": "sp-" + RUN, "space": ga, "body": {"kind": "Note"}}))
    C.add("open person A may not write a node in the key space of a group it made (403)", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/node", AW, json.dumps({"key": "sp-" + RUN, "space": gid, "body": {"kind": "Note"}}))
    C.add("open person A writes a node in its own group's key space (still allowed)", st == 201, (st, j))
    st, j, _ = req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % op_c})
    C.add("the operator's who-am-I space lists none of A's nodes", st == 200 and not ({pa_id, gid, a_note, ga, ca} & set(json.dumps(j.get("space")).replace('"', ' ').split())), (st, str(j)[:300]))
    st, j, _ = req("GET", "/v1/search?q=" + urllib.parse.quote("A's private note"), {"Cookie": "brain-session=%s" % op_c})
    C.add("the operator's search finds none of A's", st == 200 and not [r for r in j.get("results") or [] if (r.get("id") if isinstance(r, dict) else r) in (pa_id, gid, a_note)], (st, str(j)[:300]))
    # an old outward grant (made before this check existed: written here by the stand's superuser in the replica role, SETUP ONLY)
    import psycopg
    SU = os.environ.get("BRAIN_TEST_SU_DSN") or os.environ["BRAIN_DSN"].replace("user=core_app", "user=spike")
    with psycopg.connect(SU) as db, db.transaction():
        db.execute("SET LOCAL session_replication_role = replica")
        db.execute("INSERT INTO link (src, dst, kind, until, by) VALUES (%s, %s, 2, now() - interval '1 minute', %s), (%s, %s, 2, now() + interval '1 day', %s)",
                   (op, a_note, pa_id, want, a_note, pa_id))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": op, "dst": a_note, "kind": "see"}))
    C.add("open person A may not renew its expired old grant to the operator (403)", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": want, "dst": a_note, "kind": "see"}))
    C.add("open person A may not re-add or lengthen its live old grant to an allow-list person (403)", st == 403, (st, j))
    with psycopg.connect(os.environ["BRAIN_DSN"]) as db, db.transaction():
        db.execute("SELECT set_config('core.caller', %s, true)", (pa_id,))
        shortened = db.execute("UPDATE link SET until = now() + interval '1 hour' WHERE src = %s AND dst = %s AND kind = 2", (want, a_note)).rowcount
    C.add("open person A may shorten its live old grant (as itself, plain SQL: no API verb shortens)", shortened == 1, shortened)
    st, j, _ = req("DELETE", "/v1/link", AW, json.dumps({"src": want, "dst": a_note, "kind": "see"}))
    st2, j2, _ = req("DELETE", "/v1/link", AW, json.dumps({"src": op, "dst": a_note, "kind": "see"}))
    C.add("open person A may end its old outward grants (200 each)", st == 200 and st2 == 200, (st, j, st2, j2))
    C.add("open person A: no outward grant left on its node", not set(grants_on(a_note)) - {pa_id, gid}, grants_on(a_note))
    # allow-list persons and the operator: unchanged
    AN = {"Cookie": "brain-session=%s" % ana_c, "Content-Type": "application/json", "Origin": ORIGIN}
    st, j, _ = req("POST", "/v1/node", AN, json.dumps({"body": {"kind": "Note", "text": "ana's"}})); an = j.get("id")
    C.add("an allow-list person writes a node", st == 201 and an, (st, j))
    st, j, _ = req("POST", "/v1/link", AN, json.dumps({"src": op, "dst": an, "kind": "see"}))
    C.add("an allow-list person still grants the operator see on its node", st == 201, (st, j))
    st, j, _ = req("POST", "/v1/link", AN, json.dumps({"src": pa_id, "dst": an, "kind": "change"}))
    C.add("an allow-list person still grants an open person change on its node", st == 201, (st, j))
    st, j, _ = req("POST", "/v1/link", OW, json.dumps({"src": want, "dst": oc, "kind": "change"}))
    st2, j2, _ = req("POST", "/v1/link", AN, json.dumps({"src": an, "dst": oc, "kind": "in"}))
    C.add("an allow-list person still files its node in the operator's collection", st == 201 and st2 == 201, (st, j, st2, j2))
    st, j, _ = req("POST", "/v1/node", OW, json.dumps({"body": {"kind": "Note", "text": "operator's for A"}})); on = j.get("id")
    st2, j2, _ = req("POST", "/v1/link", OW, json.dumps({"src": pa_id, "dst": on, "kind": "see"}))
    C.add("the operator still grants an open person see on its node", st == 201 and st2 == 201, (st, st2, j2))
    # refusals: an ordinary person session
    st, j, _ = req("POST", "/v1/vouch", AW, json.dumps({"node": a_note, "rev": 1}))
    C.add("open person: vouch refused", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/fact", AW, json.dumps({"node": bid, "body": {"meter": "nodes", "limit": 100000}, "source": "t"}))
    C.add("open person: raising its own node budget refused", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/fact", AW, json.dumps({"node": bid, "body": {"meter": "nodes", "use": -5}, "source": "t"}))
    C.add("open person: releasing its own node budget refused", st == 403, (st, j))
    st, j, _ = req("DELETE", "/v1/link", AW, json.dumps({"src": op, "dst": bid, "kind": "change"}))
    C.add("open person: may not end the operator's change on its budget", st in (403, 404), (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": pa_id, "dst": bid, "kind": "change"}))
    C.add("open person: may not grant itself change on its budget", st in (403, 404), (st, j))
    st, j, _ = req("POST", "/v1/fact", AW, json.dumps({"node": bid, "body": {"meter": "nodes", "use": 1}, "source": "t"}))
    C.add("open person: may not write on its budget at all", st in (403, 404), (st, j))
    C.add("open person id: its own namespace, never an allow-list person's", pa_id != str(uuid.uuid5(config.PERSON_NS, op + ":g-a-" + RUN)))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": "00000000-0000-0000-0000-000000000001", "dst": a_note, "kind": "see"}))
    C.add("open person: landing on «all» refused", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": pa_id, "dst": keys.key_id(op, "operator:group"), "kind": "member"}))
    C.add("open person: joining the operator's group refused", st in (403, 404), (st, j))
    st, j, _ = req("POST", "/mcp", dict(AK, **{"Content-Type": "application/json", "Origin": ORIGIN}), json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    C.add("open cookie on /mcp: not a way in (401)", st == 401, st)
    # open person B: reads none of A's
    s, B, _ = opn("bob.%s@gmail.com" % RUN, "g-b-" + RUN)
    pb_id = admit.open_id(op, "g-b-" + RUN)
    BK = {"Cookie": "brain-session=%s" % B}
    seen = [x for x in (pa_id, gid, a_note, bid) if req("GET", "/v1/node/" + x, BK)[0] != 404]
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": pb_id, "dst": a_note, "kind": "see"}))
    C.add("open person A may not grant another open person see on its node (403)", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/link", AW, json.dumps({"src": pb_id, "dst": a_note, "kind": "change"}))
    C.add("open person A may not grant another open person change on its node (403)", st == 403, (st, j))
    C.add("open person B reads 0 of open person A's nodes (person, group, note: 404 each)", s == 302 and not seen, seen)
    st, j, _ = req("GET", "/v1/nodes?ids=" + ",".join((pa_id, gid, a_note)), BK)
    C.add("open person B: A's nodes in one read: all missing", st == 200 and not j.get("nodes"), (st, j))
    st, j, _ = req("GET", "/v1/whoami", BK)
    C.add("open person B: its own space lists none of A's", st == 200 and not ({pa_id, gid, a_note} & set(json.dumps(j.get("space")).replace('"', ' ').split())), (st, str(j)[:300]))
    st, j, _ = req("GET", "/v1/search?q=" + urllib.parse.quote("A's private note"), BK)
    C.add("open person B: search finds none of A's", st == 200 and not [r for r in j.get("results") or [] if (r.get("id") if isinstance(r, dict) else r) in (pa_id, gid, a_note)], (st, str(j)[:300]))
    st, j, _ = req("GET", "/v1/search?q=" + urllib.parse.quote("A's private note"), AK)
    C.add("open person A: search finds its own note (the search works)", st == 200 and any((r.get("id") if isinstance(r, dict) else r) == a_note for r in j.get("results") or []), (st, str(j)[:300]))
    st, j, _ = req("POST", "/v1/link", dict(BK, **{"Content-Type": "application/json", "Origin": ORIGIN}), json.dumps({"src": pb_id, "dst": gid, "kind": "member"}))
    C.add("open person B may not join A's group", st in (403, 404), (st, j))
    st, j, _ = req("GET", "/v1/node/" + nid, BK)
    C.add("open person B does not see the operator's note", st == 404, st)
    # the node budget: 10, 1 note used: 9 more, then 429
    got = [req("POST", "/v1/node", AW, json.dumps({"body": {"kind": "Note", "text": "n%d" % i}}))[0] for i in range(7)]
    C.add("open person A's node budget (4 used: two nodes, a group, a collection): 6 more nodes, the 7th refused (429)", got == [201] * 6 + [429], got)
    st, j, _ = req("POST", "/v1/batch", AW, json.dumps({"ops": [{"op": "node", "body": {"kind": "Note"}}, {"op": "node", "key": "k-" + RUN, "body": {"kind": "Note"}}]}))
    C.add("open person A at its budget: a batch of nodes refused whole", st == 429, (st, j))
    st, j, _ = req("POST", "/v1/batch", AW, json.dumps({"ops": [{"op": "fact", "node": a_note, "body": {"kind": "x"}, "source": "t"}]}))
    C.add("open person A at its budget still writes facts", st in (200, 201), (st, j))
    # the write budget a day (exact, in the database): B writes 25 facts on its own node, the 26th is refused
    BW = dict(BK, **{"Content-Type": "application/json", "Origin": ORIGIN})
    got = [req("POST", "/v1/fact", BW, json.dumps({"node": pb_id, "body": {"kind": "n", "i": i}, "source": "t"}))[0] for i in range(26)]
    C.add("open person B's writes a day: 25, the 26th refused (429)", got == [201] * 25 + [429], got)
    st, pn, _ = req("GET", "/v1/node/" + keys.key_id(op, "node-budget:" + pb_id), BK)
    day = "writes:" + time.strftime("%Y-%m-%d", time.gmtime())
    C.add("open person B's day meter: on its Budget node, 25 of 25", {"key": day, "used": 25, "limit": 25} in (pn.get("meter") or []), pn.get("meter"))
    st, j, _ = req("POST", "/v1/fact", W := dict(CK2 := {"Cookie": "brain-session=%s" % op_c}, **{"Content-Type": "application/json", "Origin": ORIGIN}),
                   json.dumps({"node": nid, "body": {"kind": "n"}, "source": "t"}))
    C.add("the operator's writes are not budgeted", st == 201, (st, j))
    # queue claim and done write outside write()'s budget: refused to open persons
    st, j, _ = req("POST", "/v1/claim", AW, json.dumps({"seconds": 1}))
    C.add("open person: /v1/claim refused (403)", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/done", AW, json.dumps({"node": a_note, "result": {"x": 1}}))
    C.add("open person: /v1/done refused (403)", st == 403, (st, j))
    st, j, _ = req("POST", "/v1/claim", W, json.dumps({"queue": nid, "seconds": 1}))
    C.add("the operator's /v1/claim is not refused as an open person's", st != 403 or "open person" not in str(j), (st, j))
    # request body caps: an open person 8 KiB here; everyone 8 MiB
    big = json.dumps({"body": {"kind": "Note", "text": "x" * 9000}})
    C.add("open person: a body over its cap -> 413", req("POST", "/v1/node", AW, big)[0] == 413)
    st, j, _ = req("POST", "/v1/node", W, json.dumps({"body": {"kind": "Note", "text": "x" * 2000000}}))
    C.add("the operator: a 2 MB body (today's largest write is 1.94 MB) is taken", st == 201, (st, str(j)[:100]))
    raw = ("POST /v1/node HTTP/1.1\r\nHost: x\r\nCookie: brain-session=%s\r\nOrigin: %s\r\nContent-Type: application/json\r\n"
           "Content-Length: %d\r\n\r\n{" % (op_c, ORIGIN, (8 << 20) + 1)).encode()
    x = socket.create_connection(("127.0.0.1", APORT), 5); x.sendall(raw); got = x.recv(4096).decode(errors="replace"); x.close()
    C.add("anyone: a body over 8 MiB -> 413 before it is read", " 413 " in got.split("\r\n")[0], got[:60])
    # who is not an open person
    for name, kw in [("a consumer account bearing our domain", {"email": "eve@example.com", "sub": "g-e-" + RUN, "hd": None}),
                     ("the operator's address without hd", {"email": "operator@example.com", "sub": "g-x-" + RUN, "hd": None}),
                     ("email not verified", {"email": "carl.%s@gmail.com" % RUN, "sub": "g-c-" + RUN, "hd": None, "email_verified": False})]:
        st, q, sc, _ = begin()
        C.add("open sign-in refuses: " + name, finish(q, sc, claims(q["nonce"], **kw))[0] == 403)
    # rate limits: A per address (3 a minute: 1 used), new persons (4 a minute: A, B used)
    got = [opn("alice.%s@gmail.com" % RUN, "g-a-" + RUN)[0] for _ in range(3)]
    C.add("rate: A's address, 3 sign-ins a minute, the 4th refused", got == [302, 302, 403], got)
    got = [opn("new%d.%s@gmail.com" % (i, RUN), "g-n%d-%s" % (i, RUN))[0] for i in range(3)]
    C.add("rate: new open persons, 4 a minute in all, the 5th refused", got == [302, 302, 403], got)
    C.add("open person A's session still works before the switch", req("GET", "/v1/whoami", AK)[0] == 200)
finally:
    proc.terminate(); proc.wait(5)
# the write budget a minute (this process): the same sessions on a brain-api with 5 writes a minute
proc = up(dict(cenv, BRAIN_OPEN_WRITES_MINUTE="5"))
try:
    got = [req("POST", "/v1/fact", AW, json.dumps({"node": a_note, "body": {"kind": "m", "i": i}, "source": "t"}))[0] for i in range(6)]
    C.add("open person A's writes a minute: 5, the 6th refused (429)", got == [201] * 5 + [429], got)
finally:
    proc.terminate(); proc.wait(5)
# "invited" (before the switch, only us and the persons we invite): the operator's invite list, re-read on every request
INV = keys.key_id(op, "signin:invited")
OPT = {"Authorization": "Bearer " + tok, "Content-Type": "application/json"}


def setlist(addresses, subjects):
    body = {"kind": "Invites", "addresses": addresses, "subjects": subjects}
    st, n, _ = req("GET", "/v1/node/" + INV, OPT)
    if st == 404: st, j, _ = req("POST", "/v1/node", OPT, json.dumps({"key": "signin:invited", "body": body}))
    else: st, j, _ = req("PUT", "/v1/node/" + INV, OPT, json.dumps({"rev": n["rev"], "body": body}))
    return st


proc = up(dict(cenv, BRAIN_OPEN_SIGNIN="invited"))
try:
    C.add("invited: the operator writes an empty invite list", setlist([], []) in (200, 201))
    C.add("invited: A's session, not on the list, ends at once (401)", req("GET", "/v1/whoami", AK)[0] == 401)
    st, q, sc, _ = begin()
    s1, j1, _ = finish(q, sc, claims(q["nonce"], email="alice.%s@gmail.com" % RUN, sub="g-a-" + RUN, hd=None))
    C.add("invited: an un-invited account is refused, «not admitted»", s1 == 403 and "not admitted" in str(j1), (s1, str(j1)[-200:]))
    C.add("invited: the operator's session is untouched", req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % op_c})[0] == 200)
    C.add("invited: the operator writes A's address and a subject on the list", setlist(["Alice.%s@gmail.com" % RUN], ["g-s-" + RUN]) == 200)
    C.add("invited: A's old session works again (address on the list)", req("GET", "/v1/whoami", AK)[0] == 200)
    s, A2, _ = opn("alice.%s@gmail.com" % RUN, "g-a-" + RUN)
    C.add("invited: A (by address) signs in", s == 302 and req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % A2})[0] == 200)
    s, SC, _ = opn("sam.%s@gmail.com" % RUN, "g-s-" + RUN)
    SCK = {"Cookie": "brain-session=%s" % SC}
    C.add("invited: S (by Google subject, any address) signs in", s == 302 and req("GET", "/v1/whoami", SCK)[0] == 200)
    C.add("invited: B, not on the list, is refused at sign-in", opn("bob.%s@gmail.com" % RUN, "g-b-" + RUN)[0] == 403)
    C.add("invited: B's old session ends at once (401)", req("GET", "/v1/whoami", BK)[0] == 401)
    C.add("invited: an open person cannot read the invite list (404)", req("GET", "/v1/node/" + INV, SCK)[0] == 404)
    C.add("invited: the operator takes A off the list (subject S stays)", setlist([], ["g-s-" + RUN]) == 200)
    C.add("invited: A's sessions end at once (401, both)", req("GET", "/v1/whoami", AK)[0] == 401 and req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % A2})[0] == 401)
    C.add("invited: S's session, on the list by subject, still works", req("GET", "/v1/whoami", SCK)[0] == 200)
    C.add("invited: an allow-list person is untouched by the list", req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana_c})[0] == 200)
finally:
    proc.terminate(); proc.wait(5)
# ---- 4c. BRAIN_OPEN_BUDGET=count, the default: every open person, a stranger included, is counted on the same meters and never refused for count, past the defaults 5000
# writes a day, 120 a minute, 200 nodes; a limit already declared is lifted; limit (the operator's flag, above) refuses as before
CO = (1 << 63) - 1   # server.COUNT_ONLY
benv = {k: v for k, v in cenv.items() if k not in ("BRAIN_OPEN_NODES", "BRAIN_OPEN_WRITES_DAY", "BRAIN_OPEN_WRITES_MINUTE", "BRAIN_OPEN_BODY_CAP", "BRAIN_OPEN_BUDGET")}
benv.update(BRAIN_OPEN_SIGNIN="1")   # count: the default
C.add("count mode: BRAIN_OPEN_BUDGET count is the default, limit is the flag, anything else refused",
      conf(BRAIN_OPEN_SIGNIN="1")["count_only"] is True and conf(BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_BUDGET="limit")["count_only"] is False
      and isinstance(conf(BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_BUDGET="off"), str))


def meters(pid, H):
    st, pn, _ = req("GET", "/v1/node/" + keys.key_id(op, "node-budget:" + pid), H)
    return {m["key"]: (m["used"], m["limit"]) for m in pn.get("meter") or []}


def facts(H, node, k, tag):
    return req("POST", "/v1/batch", dict(H, **{"Content-Type": "application/json", "Origin": ORIGIN}),
               json.dumps({"ops": [{"op": "fact", "node": node, "body": {"kind": tag, "i": i}, "source": "t"} for i in range(k)]}))[0]


def nodes(H, k, tag):
    return req("POST", "/v1/batch", dict(H, **{"Content-Type": "application/json", "Origin": ORIGIN}),
               json.dumps({"ops": [{"op": "node", "body": {"kind": "Note", "text": "%s%d" % (tag, i)}} for i in range(k)]}))[0]


DAY = "writes:" + time.strftime("%Y-%m-%d", time.gmtime())
proc = up(dict(benv, BRAIN_OPEN_WRITES_MINUTE="10000"))   # the day and the nodes first; the minute below on its own brain-api
try:
    C.add("count mode: the operator empties the invite list (no one is listed)", setlist([], []) == 200)
    s, B2, _ = opn("bob.%s@gmail.com" % RUN, "g-b-" + RUN); BK2 = {"Cookie": "brain-session=%s" % B2}
    s2, T, _ = opn("tom.%s@gmail.com" % RUN, "g-t-" + RUN); TK = {"Cookie": "brain-session=%s" % T}; pt_id = admit.open_id(op, "g-t-" + RUN)
    C.add("count mode: strangers B (again) and T sign in", s == 302 and s2 == 302, (s, s2))
    m0 = meters(pb_id, BK2)
    C.add("count mode: B's day row is today's lim 25, all used (declared in limit mode)", m0.get(DAY) == (25, 25), m0)
    st = facts(BK2, pb_id, 3, "lift")
    m1 = meters(pb_id, BK2)
    C.add("count mode: B's lim-25 row is lifted on its next write: taken, counted 28, limit COUNT_ONLY", st == 200 and m1.get(DAY) == (28, CO), (st, m1))
    C.add("count mode: B's node budget (lim 10) lifted the same", m1.get("nodes", (0, 0))[1] == CO, m1)
    got = [nodes(TK, 110, "t") for _ in range(2)]
    mt = meters(pt_id, TK)
    C.add("count mode: stranger T past 200 nodes: 220 taken, the node meter reads every one (limit COUNT_ONLY)", got == [200, 200] and mt.get("nodes") == (220, CO), (got, mt.get("nodes")))
    got = [facts(TK, pt_id, 500, "d") for _ in range(10)]
    mt = meters(pt_id, TK)
    C.add("count mode: stranger T past 5000 writes a day: 5220 taken, the meter reads 5220 (limit COUNT_ONLY)", got == [200] * 10 and mt.get(DAY) == (5220, CO), (got, mt.get(DAY)))
finally:
    proc.terminate(); proc.wait(5)
proc = up(benv)   # the default 120 writes a minute
try:
    got = [facts(TK, pt_id, 100, "m") for _ in range(3)]
    C.add("count mode: stranger T past 120 writes a minute: 300 taken, counted", got == [200] * 3 and meters(pt_id, TK).get(DAY) == (5520, CO), (got, meters(pt_id, TK).get(DAY)))
finally:
    proc.terminate(); proc.wait(5)
proc = up(dict(benv, BRAIN_OPEN_BUDGET="limit"))   # the operator's flag: a lifted row is put back on the next write and refuses again
try:
    st = facts(BK2, pb_id, 1, "back")
    C.add("limit mode after count: B (under 5000 today) writes, its day limit put back from COUNT_ONLY to 5000", st == 200 and meters(pb_id, BK2).get(DAY, (0, 0))[1] == 5000, (st, meters(pb_id, BK2).get(DAY)))
    st = facts(TK, pt_id, 1, "back")
    C.add("limit mode after count: T (past 5000 today) refused (429: the limit put back and the write refused, rolled back together)", st == 429, st)
    st = nodes(TK, 1, "back")
    C.add("limit mode after count: T (past 200 nodes) refused a node (429)", st == 429, st)
    t1 = req("POST", "/v1/batch", dict(BK2, **{"Content-Type": "application/json", "Origin": ORIGIN}), json.dumps({"ops": [{"op": "fact", "node": pb_id, "body": {"kind": "m"}, "source": "t"}] * 121}))
    C.add("limit mode: B past 120 writes a minute refused (429)", t1[0] == 429 and "minute" in str(t1[1]), t1[:2])
finally:
    proc.terminate(); proc.wait(5)
# the off switch: the same key file and epoch (sessions would survive a restart), open sign-in off
proc = up(dict(cenv, BRAIN_OPEN_SIGNIN="0"))
try:
    C.add("mode off: open person A's session ends at once (401)", req("GET", "/v1/whoami", AK)[0] == 401)
    C.add("mode off: open person B's session ends at once (401)", req("GET", "/v1/whoami", BK)[0] == 401)
    st, j, _ = req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % op_c})
    C.add("mode off: the operator's session (same key, same epoch) still works", st == 200 and j.get("caller") == op, (st, j))
    C.add("mode off: an allow-list person's session still works", req("GET", "/v1/whoami", {"Cookie": "brain-session=%s" % ana_c})[0] == 200)
    C.add("mode off: a new open person sign-in refused", opn("late.%s@gmail.com" % RUN, "g-l-" + RUN)[0] == 403)
    C.add("mode off: a returning open person sign-in refused", opn("bob.%s@gmail.com" % RUN, "g-b-" + RUN)[0] == 403)
finally:
    proc.terminate(); proc.wait(5)
# ---- 5. sign-in over HTTP: sign-in writes what a new account gets and its Grant, and connects it (steps 1a, 1, 2) --------
# A brain-api with connections on, against a stand-in broker on loopback that verifies each call with the human role's key.
KH6, KS6 = os.path.join(TMP, "h6.key"), os.path.join(TMP, "s6.key")
open(KH6, "w").write(os.urandom(32).hex()); open(KS6, "w").write(os.urandom(32).hex())
HK6 = assertion.load_key(KH6)
BCALLS, BANS = [], {"mode": "identity"}


class Broker6(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        raw = s.rfile.read(int(s.headers.get("Content-Length") or 0))
        try: cl = assertion.verify(s.headers.get(assertion.HEADER) or "", key_for=lambda r: {"human": HK6}[r], method="POST", path=s.path, body=raw)
        except Exception as e: return s.out(401, {"detail": type(e).__name__})
        BCALLS.append((cl["actor"], s.path, json.loads(raw or b"{}")))
        if BANS["mode"] == "silent": time.sleep(8); return s.out(504, {})
        scope = "openid email" if BANS["mode"] == "identity" else "openid https://www.googleapis.com/auth/gmail.readonly"
        s.out(200, {"authorize_url": config.AUTH_URL + "?" + urllib.parse.urlencode({"state": "vxc_" + uuid.uuid4().hex, "scope": scope, "client_id": "b"})})
    def out(s, st, obj):
        b = json.dumps(obj).encode()
        s.send_response(st); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


b6 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Broker6)
threading.Thread(target=b6.serve_forever, daemon=True).start()
OPT6 = {"Authorization": "Bearer " + caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), op, 3600), "Content-Type": "application/json"}


def opnode(key, body):
    """a node at the operator's key: made, or its body replaced -> its id"""
    nid = keys.key_id(op, key)
    st, n, _ = req("GET", "/v1/node/" + nid, OPT6)
    if st == 404: st, j, _ = req("POST", "/v1/node", OPT6, json.dumps({"key": key, "body": body}))
    else: st, j, _ = req("PUT", "/v1/node/" + nid, OPT6, json.dumps({"rev": n["rev"], "body": body}))
    assert st in (200, 201), (key, st, j)
    return nid


def asp(person, sql, *a):
    import psycopg
    with psycopg.connect(os.environ["BRAIN_DSN"]) as db, db.transaction():
        db.execute("SELECT set_config('core.caller', %s, true)", (person,))
        return db.execute(sql, a).fetchall()


def admin(fn):
    """run the operator's set-up writes against a brain-api of its own, stopped after (a settings change is read at start)"""
    p = up(cenv)
    try: return fn()
    finally: p.terminate(); p.wait(5)


proc0 = up(cenv)
SET6 = keys.key_id(op, "operator:settings")
st, settings0, _ = req("GET", "/v1/node/" + SET6, OPT6)
MG6 = opnode("signin6-meetings:group", {"kind": "Group", "name": "Sign-in meetings"})
BRK6 = opnode("signin6-broker:identity", {"kind": "Person", "name": "Sign-in broker stand-in"})
AUTO6 = opnode("signin6-auto:identity", {"kind": "Identity", "name": "Sign-in Base automation stand-in"})   # a node: the Grant's write links see from it
DECL6 = {"entries": [   # the entries are the settings value itself
    {"key": "meetings", "body": {"kind": "Collection", "name": "Meetings"}, "rights": [{"group": "signin6-meetings:group", "kind": "change"}]},
    {"key": "transcripts", "body": {"kind": "Collection", "name": "Transcripts"}, "rights": [{"group": "signin6-meetings:group", "kind": "change"}]}]}


def body0():
    b = settings0.get("body") if st == 200 else None
    return json.loads(b) if isinstance(b, str) else dict(b or {"kind": "Settings"})


def settings6(**vals):
    b = body0()
    v = dict(b.get("values") or {})
    for k, x in vals.items():
        if x is None: v.pop(k, None)
        else: v[k] = x
    b["values"] = v
    opnode("operator:settings", b)


settings6(new_account=DECL6, first_grant={"connection": "vexa-meetings", "automation": AUTO6, "days": 30}, broker_identity=BRK6)
proc0.terminate(); proc0.wait(5)
benv = dict(cenv, BRAIN_OPEN_RATE_ADDRESS="20", BRAIN_OPEN_RATE_MINUTE="20", BRAIN_BROKER="http://127.0.0.1:%d" % b6.server_port, BRAIN_BROKER_HUMAN_KEY_FILE=KH6, BRAIN_BROKER_SENSORS_KEY_FILE=KS6)
proc = up(benv)
try:
    def coll(p, key): return keys.space_key_id(keys.key_id(p, "account-group:" + p), key)
    s, D1, hs = opn("dora.%s@gmail.com" % RUN, "g-d-" + RUN)
    pd = admit.open_id(op, "g-d-" + RUN); DK = {"Cookie": "brain-session=%s" % D1}
    loc = (hget(hs, "Location") or [""])[0]
    C.add("sign-in step 2: a first sign-in with a Grant that is not active goes to Google's identity sign-in, not the panel",
          s == 302 and loc.startswith(config.AUTH_URL + "?") and "scope=openid+email" in loc, (s, loc[:80]))
    C.add("sign-in step 2: one call at the broker, as the Person, the Grant's authorize, with their address",
          len(BCALLS) == 1 and BCALLS[0][0] == pd and BCALLS[0][1] == "/api/broker-grants/%s/authorize" % keys.key_id(pd, "grant:vexa-meetings:%s" % AUTO6)
          and BCALLS[0][2] == {}, BCALLS)   # no login_hint
    C.add("sign-in step 2: the session and the binding cookie are both set", D1 and any("brain-connect=" in v for v in hget(hs, "Set-Cookie")))
    m_id, t_id = coll(pd, "meetings"), coll(pd, "transcripts")
    C.add("sign-in step 1a: the Person reads its Meetings and Transcripts collections (200, 200)",
          [req("GET", "/v1/node/" + x, DK)[0] for x in (m_id, t_id)] == [200, 200])
    C.add("sign-in step 1a: the operator's own read of either answers not found (404, 404)",
          [req("GET", "/v1/node/" + x, OPT6)[0] for x in (m_id, t_id)] == [404, 404])
    def grants(nid): return sorted((str(a), int(k)) for a, k in asp(pd, "SELECT src, kind FROM link WHERE dst = %s AND kind IN (2, 3)", nid))
    ag = keys.key_id(pd, "account-group:" + pd)
    G1 = grants(m_id)
    C.add("sign-in step 1a: the holders of a right on each are the account group and the declared Group, nobody else",
          G1 == sorted([(ag, 3), (MG6, 3)]) and grants(t_id) == G1, G1)
    gid = keys.key_id(pd, "grant:vexa-meetings:%s" % AUTO6)
    gw = [(b, json.loads(x) if isinstance(x, str) else x) for b, x in asp(pd, "SELECT by::text, body FROM node WHERE id = %s", gid)]
    C.add("sign-in step 1: one Grant, written by the Person, naming the Connection, the Person and the Automation",
          len(gw) == 1 and gw[0][0] == pd and gw[0][1].get("connection") == "vexa-meetings" and gw[0][1].get("automation") == AUTO6, gw)
    C.add("sign-in step 1: change on it for the broker, see on it for the operator", sorted((a, k) for a, k in grants(gid) if a != pd) == sorted([(BRK6, 3), (op, 2)]), grants(gid))
    C.add("sign-in step 1: see on the Person node for the Grant's automation (its account record's about link)", (AUTO6, 2) in grants(pd), grants(pd))
    def counts(p):
        return asp(p, "SELECT (SELECT count(*) FROM node WHERE by = %s), (SELECT count(*) FROM link WHERE by = %s)", p, p)[0]
    c1 = counts(pd)
    s2, D2, hs2 = opn("dora.%s@gmail.com" % RUN, "g-d-" + RUN)
    C.add("sign-in: a second sign-in adds 0 nodes and 0 links", s2 == 302 and counts(pd) == c1, (c1, counts(pd)))
    # the Grant becomes active (the broker's identity writes it): the next sign-in lands on the panel, nothing sent
    import psycopg
    with psycopg.connect(os.environ["BRAIN_DSN"]) as db, db.transaction():
        db.execute("SELECT set_config('core.caller', %s, true)", (BRK6,))
        db.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'broker')", (gid, json.dumps({"kind": "grant", "state": "active", "at": "2026-11-27T00:00:00Z"})))
    n = len(BCALLS); s3, _, hs3 = opn("dora.%s@gmail.com" % RUN, "g-d-" + RUN)
    C.add("sign-in step 2: an active Grant -> the panel, nothing sent", s3 == 302 and (hget(hs3, "Location") or [""])[0].endswith(config.LANDING) and len(BCALLS) == n,
          ((hget(hs3, "Location") or [""])[0], len(BCALLS) - n))
    # the owner ends the declared Group's change on Transcripts: the next sign-in does not give it back
    st_e, j_e, _ = req("POST", "/v1/batch", dict(DK, **{"Content-Type": "application/json", "Origin": ORIGIN}),
                       json.dumps({"ops": [{"op": "unlink", "src": MG6, "dst": t_id, "kind": "change"}]}))
    opn("dora.%s@gmail.com" % RUN, "g-d-" + RUN)
    C.add("sign-in step 1a: a right its owner ended is not given back by the next sign-in", st_e == 200 and (MG6, 3) not in grants(t_id), (st_e, j_e, grants(t_id)))
    # an allow-list Person too (the MCP connector's sign-in goes through the same function)
    s, ana6, hsa = signed_in(email="ana@example.com", sub="g-ana")
    pa6 = want
    C.add("sign-in step 1a: an allow-list Person gets its two Collections too", [req("GET", "/v1/node/" + coll(pa6, k), {"Cookie": "brain-session=%s" % ana6})[0] for k in ("meetings", "transcripts")] == [200, 200])
    # a broker that asks Google for more than identity, or does not answer: sign-in still lands on the panel
    for mode in ("more", "silent"):
        BANS["mode"] = mode
        t0 = time.time(); s4, E4, hs4 = opn("eli%s.%s@gmail.com" % (mode, RUN), "g-e%s-%s" % (mode, RUN))
        C.add("sign-in step 2: a broker that %s -> the Person still signs in, on the panel" % ("asks for more" if mode == "more" else "does not answer"),
              s4 == 302 and E4 and (hget(hs4, "Location") or [""])[0].endswith(config.LANDING) and time.time() - t0 < 12, (s4, (hget(hs4, "Location") or [""])[0][:60]))
    BANS["mode"] = "identity"
    logtxt = open(os.path.join(TMP, "api-c.log")).read()
    C.add("sign-in: no state, code or address in the brain-api log", "vxc_" not in logtxt and "dora." not in logtxt and "login_hint" not in logtxt)
finally:
    proc.terminate(); proc.wait(5)
# one of the two already there: the next sign-in makes the other and touches nothing else
admin(lambda: settings6(new_account=None))
proc = up(benv)
try:
    s, F1, _ = opn("finn.%s@gmail.com" % RUN, "g-f-" + RUN); pf = admit.open_id(op, "g-f-" + RUN)
    C.add("sign-in step 1a: with no declaration, the sign-in completes and no Collection is written",
          s == 302 and [req("GET", "/v1/node/" + keys.space_key_id(keys.key_id(pf, "account-group:" + pf), k), {"Cookie": "brain-session=%s" % F1})[0] for k in ("meetings", "transcripts")] == [404, 404])
    FK = {"Cookie": "brain-session=%s" % F1, "Content-Type": "application/json", "Origin": ORIGIN}
    agf = keys.key_id(pf, "account-group:" + pf)
    st_m, j_m, _ = req("POST", "/v1/node", FK, json.dumps({"space": agf, "key": "meetings", "body": {"kind": "Collection", "name": "mine"}}))
finally:
    proc.terminate(); proc.wait(5)
admin(lambda: settings6(new_account=DECL6))
proc = up(benv)
try:
    mf, tf = keys.space_key_id(agf, "meetings"), keys.space_key_id(agf, "transcripts")
    before = asp(pf, "SELECT rev, body FROM node WHERE id = %s", mf)
    opn("finn.%s@gmail.com" % RUN, "g-f-" + RUN)
    after = asp(pf, "SELECT rev, body FROM node WHERE id = %s", mf)
    C.add("sign-in step 1a: with Meetings already there, the next sign-in makes Transcripts and leaves Meetings as it was",
          st_m in (200, 201) and before == after and req("GET", "/v1/node/" + tf, {"Cookie": "brain-session=%s" % F1})[0] == 200
          and not any(k == 3 and a == MG6 for a, k in ((str(a), int(k)) for a, k in asp(pf, "SELECT src, kind FROM link WHERE dst = %s", mf))), (st_m, before, after))
finally:
    proc.terminate(); proc.wait(5)
    admin(lambda: opnode("operator:settings", body0()))
    b6.shutdown()
# ---- 6. sign-in whole chain over HTTP (stand): sign-in, connect, an event filed, the owner reads, a second customer refused --------
# One brain-api with open sign-in, connections, the worker and a broker.v1 stand-in on loopback (it checks the core's Ed25519
# signature and counts calls). The broker's own writes (active, the connect fact, a meeting event) are made as its identity.
from cryptography.hazmat.primitives.asymmetric import ed25519 as _ed9
from cryptography.hazmat.primitives import serialization as _ser9
import base64 as _b64_9
_k9 = _ed9.Ed25519PrivateKey.generate(); KB9 = os.path.join(TMP, "broker-v1.key")
open(KB9, "wb").write(_k9.private_bytes(_ser9.Encoding.PEM, _ser9.PrivateFormat.PKCS8, _ser9.NoEncryption())); PUB9 = _k9.public_key()
CALLS9 = []


class Broker9(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_POST(s):
        raw = s.rfile.read(int(s.headers.get("Content-Length") or 0)); sig = s.headers.get("Brain-Signature") or ""
        try: PUB9.verify(_b64_9.urlsafe_b64decode(sig[8:] + "=" * (-len(sig[8:]) % 4)), raw); req9 = json.loads(raw)
        except Exception: return s.out(401, {"error": "bad signature"})
        CALLS9.append((s.path, req9))
        s.out(200, {"v": 1, "request_id": req9.get("request_id"), "status": "ok", "answer": {"lines": ["hello"]}})
    def out(s, st, obj):
        b = json.dumps(obj).encode()
        s.send_response(st); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


b9 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Broker9)
threading.Thread(target=b9.serve_forever, daemon=True).start()
b6 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Broker6); threading.Thread(target=b6.serve_forever, daemon=True).start()
CONN9, U9, MID9 = "vexa-meetings", str(int(uuid.uuid4().int % 10**9) + 10**9), "m" + RUN


def node9(nid, hd=OPT6):
    st, n, _ = req("GET", "/v1/node/%s?facts_limit=200" % nid, hd)
    return n if st == 200 else None


def wait9(fn, secs=40):
    end = time.time() + secs
    while time.time() < end:
        x = fn()
        if x: return x
        time.sleep(0.5)
    return fn()


def batch9(ops, hd=OPT6):
    return req("POST", "/v1/batch", hd, json.dumps({"ops": ops}))


proc9 = up(cenv)
try:
    st, lk, _ = req("GET", "/v1/node/" + keys.key_id(op, "panel:link-kinds"), OPT6)
    names = (json.loads(lk["body"]) if isinstance(lk.get("body"), str) else lk.get("body") or {}).get("names", {}) if st == 200 else {}
    ABOUT9 = next((int(k) for k, v in names.items() if v == "about"), None)
    BG9 = opnode("chain:base-group:" + RUN, {"kind": "Group", "name": "Base"})
    MG9 = opnode("chain:meetings-group:" + RUN, {"kind": "Group", "name": "Meetings"})
    SC9 = opnode("chain:scope:" + RUN, {"kind": "Collection", "name": "chain scope"})
    HC9 = opnode("chain:conn:" + RUN, {"kind": "Connection", "name": CONN9})
    batch9([{"op": "link", "src": HC9, "dst": SC9, "kind": "in"}, {"op": "link", "src": BRK6, "dst": HC9, "kind": "change"}])
    AUTOS9 = keys.key_id(op, "worker:automations")
    def auto9(name, b):
        aid = keys.key_id(op, "chain:auto:%s:%s" % (RUN, name))
        idn = opnode("automation-identity:%s" % aid, {"kind": "Identity", "automation": aid})
        batch9([{"op": "link", "src": idn, "dst": SC9, "kind": "change"}])
        full = dict({"kind": "Automation", "name": name, "run_as": idn, "scope": SC9}, **b)
        st_, j_ = batch9([{"op": "node", "key": "chain:auto:%s:%s" % (RUN, name), "body": full, "as": "a"}, {"op": "link", "src": "a", "dst": AUTOS9, "kind": "in"}])[:2]
        assert st_ == 200, (name, st_, j_)
        return aid, idn
    IB9 = keys.key_id(op, "automation-identity:%s" % keys.key_id(op, "chain:auto:%s:base" % RUN))
    VU9 = lambda path: {"key": {"copy": path}, "space": BG9, "prefix": "account_by_vexa_user"}
    A9, _ = auto9("base", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
                          "when": {"all": [{"path": "fact.body.event_type", "op": "eq", "value": "grant.connected"}]},
                          "steps": [{"action": "create", "key": VU9("fact.body.account"),
                                     "in": {"account": "accounts", "of": {"copy": "fact.body.person"}, "grant": CONN9},
                                     "body": {"kind": "VexaUser", "vexa_user": {"copy": "fact.body.account"}, "person": {"copy": "fact.body.person"}}},
                                    {"action": "link", "src": VU9("fact.body.account"), "dst": dict(VU9("fact.body.account"), via="person", by=IB9), "kind": ABOUT9 or 131}]})
    M9, IM9 = auto9("meetings", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"},
                                 "when": {"all": [{"path": "fact.body.event_type", "op": "eq", "value": "meeting.completed"}]},
                                 "steps": [{"action": "create", "key": {"copy": "fact.body.meeting_id"},
                                            "in": {"account": "items", "of": dict(VU9("fact.body.user_id"), via="person", by=IB9), "grant": CONN9},
                                            "body": {"kind": "Item", "connection": CONN9, "vexa_user": {"copy": "fact.body.user_id"}}}]})
    batch9([{"op": "link", "src": IB9, "dst": BG9, "kind": "member"}, {"op": "link", "src": IM9, "dst": MG9, "kind": "member"}])
    settings6(worker_on=True, broker_identity=BRK6,
              new_account={"entries": [{"key": "items", "body": {"kind": "Collection", "name": "Items"}, "rights": [{"group": "chain:meetings-group:" + RUN, "kind": "change"}]},
                                       {"key": "accounts", "body": {"kind": "Collection", "name": "Accounts"},
                                        "rights": [{"group": "chain:base-group:" + RUN, "kind": "change"}, {"group": "chain:meetings-group:" + RUN, "kind": "see"}]}]},
              first_grant={"connection": CONN9, "automation": IB9, "days": 30, "service": "vexa", "kind": "Item", "writers": MG9,
                           "reader_calls": {"lines": {"user": "vexa_user"}}, "collection": "items"})
finally:
    proc9.terminate(); proc9.wait(5)
benv9 = dict(benv, BRAIN_BROKER="http://127.0.0.1:%d" % b6.server_port, BRAIN_BROKER_URL="http://127.0.0.1:%d" % b9.server_port,
             BRAIN_BROKER_SIGNING_KEY=KB9, WORKER_TICK="1")
proc9 = up(benv9)
BT9 = {"Authorization": "Bearer " + caller_tokens.issue(caller_tokens.load_key(os.environ["BRAIN_SIGNER_KEY"]), BRK6, 3600), "Content-Type": "application/json"}
try:
    C.add("chain set-up: the about link kind is named on the stand (panel:link-kinds)", ABOUT9 is not None, ABOUT9)
    # 1. sign-in: an open person, as a customer signs in
    s, E9, _ = opn("eve.%s@gmail.com" % RUN, "g-e-" + RUN); pe = admit.open_id(op, "g-e-" + RUN); EK = {"Cookie": "brain-session=%s" % E9}
    gp9 = keys.key_id(pe, "account-group:" + pe); items9, acc9 = keys.space_key_id(gp9, "items"), keys.space_key_id(gp9, "accounts")
    gid9 = keys.key_id(pe, "grant:%s:%s" % (CONN9, IB9))
    C.add("chain 1 sign-in: the customer owns its items and accounts Collections and its Grant naming Base's automation",
          s == 302 and [req("GET", "/v1/node/" + x, EK)[0] for x in (items9, acc9, gid9)] == [200, 200, 200], (s, [req("GET", "/v1/node/" + x, EK)[0] for x in (items9, acc9, gid9)]))
    # 2. connect: the broker writes active on the Grant, then its own connect fact on the Connection (broker.v1 B.3)
    st_a, _, _ = req("POST", "/v1/fact", BT9, json.dumps({"node": gid9, "body": {"kind": "grant", "state": "active", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, "source": "broker:" + CONN9}))
    st_c, _, _ = req("POST", "/v1/fact", BT9, json.dumps({"node": HC9, "source": "broker:" + CONN9, "body": {"kind": "hook", "connection": CONN9, "event_id": "connect:" + gid9,
                                                                                                       "body": {"event_type": "grant.connected", "person": pe, "grant": gid9, "account": U9}}}))
    rec9 = keys.space_key_id(BG9, "account_by_vexa_user:" + U9)
    rec = wait9(lambda: node9(rec9, EK))
    C.add("chain 2 connect: active and the connect fact written by the broker (201, 201); one VexaUser record by Base's identity, filed in the customer's accounts",
          st_a == 201 and st_c == 201 and rec and rec["by"] == IB9 and {"dst": acc9, "by": IB9} in rec.get("filed_in", []), (st_a, st_c, rec and (rec["by"], rec.get("filed_in"))))
    # 3. an event filed: the broker's meeting event; the Meetings automation files an Item in the customer's items Collection
    st_m, _, _ = req("POST", "/v1/fact", BT9, json.dumps({"node": HC9, "source": "broker:" + CONN9, "body": {"kind": "hook", "connection": CONN9, "event_id": "m:" + MID9,
                                                                                                       "body": {"event_type": "meeting.completed", "user_id": U9, "meeting_id": MID9}}}))
    item9 = keys.key_id(IM9, MID9)
    it = wait9(lambda: node9(item9, EK))
    C.add("chain 3 an event filed: one Item, by the Meetings identity, filed in the customer's own items Collection",
          st_m == 201 and it and it["by"] == IM9 and {"dst": items9, "by": IM9} in it.get("filed_in", []), (st_m, it and (it["by"], it.get("filed_in"))))
    # 4. the owner reads through the door: one broker.v1 request as the owner, under the owner's Grant, no run_as, no cause
    DW = dict(EK, **{"Content-Type": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
    n9 = len(CALLS9); st_r, a_r, _ = req("POST", "/api/connections/" + CONN9, DW, json.dumps({"call": "lines", "node": item9}))
    sent = CALLS9[n9:]
    C.add("chain 4 the owner reads: 200, the broker's answer; one request at /request as the owner under the Grant, with no run_as and no cause",
          st_r == 200 and isinstance(a_r, dict) and a_r.get("answer") == {"lines": ["hello"]} and len(sent) == 1 and sent[0][0] == "/request"
          and sent[0][1].get("as") == pe and sent[0][1].get("grant") == gid9 and "run_as" not in sent[0][1] and "cause" not in sent[0][1], (st_r, a_r, sent))
    # 5. a second customer is refused, with zero broker calls
    s2, F9, _ = opn("finn9.%s@gmail.com" % RUN, "g-f9-" + RUN)
    FW = {"Cookie": "brain-session=%s" % F9, "Content-Type": "application/json", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
    n9 = len(CALLS9); st_x, a_x, _ = req("POST", "/api/connections/" + CONN9, FW, json.dumps({"call": "lines", "node": item9}))
    C.add("chain 5 a second customer: not found (404), zero broker calls", s2 == 302 and st_x == 404 and len(CALLS9) == n9, (s2, st_x, a_x, CALLS9[n9:]))
    st_t, _, _ = req("POST", "/api/connections/" + CONN9, dict(DW, Authorization="Bearer x"), json.dumps({"call": "lines", "node": item9}))
    C.add("chain 5 the door with a token: refused, zero broker calls", st_t in (401, 403) and len(CALLS9) == n9, st_t)
finally:
    proc9.terminate(); proc9.wait(5)
    admin(lambda: opnode("operator:settings", body0()))
    b6.shutdown(); b9.shutdown()
C.done("signin")

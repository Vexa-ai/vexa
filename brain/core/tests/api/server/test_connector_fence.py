"""connector filing · an open person's MCP connector token whose person passes signin.open_may_step_up (invited or named by the
operator, holding the operator's role) files (kind 5) into a collection others hold (server.connector_files, open_guard files);
nothing else lifts: it is never elevated, its grants and member links (kinds 1, 2, 3) and key spaces stay fenced, its budget and
queues hold, and each filing is recorded (connector_record, source "connector"). One that fails the test, and a cookie session,
are unchanged. open_guard lets a link through the fence exactly where the lift rows say so (core_write_rule_lift, stubbed here as
ROWS; the rows' own answers are tested on a database: core/tests/99_write_rule_lifts.py, 85_own_record_erase.py), so the key connect
page saves the broker's see the rows allow (own_keys._door_save). Offline: no database (a stub cursor; the test's database reads,
listed, role_holder and broker_identity, stubbed)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import own_keys
from core.api.records import batch
from core.api.records import budget
from core.api.records import keys
from core.api.records import settings
from core.api.request import context
from core.api.request import errors
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import step_up
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys
settings.core_setting = lambda k: None   # no class enforced: the settings read needs a database
import json

C = client.Checks()
P, SHARED, OTHER, NODE = keys.fid(81), keys.fid(82), keys.fid(83), keys.fid(84)
INVITED = "fixture-invited-81"            # a fixture stand-in for an invited address (no real address in tests)


BID, KEYREC, OAUTHREC, THEIRS, PLAIN = keys.fid(85), keys.fid(86), keys.fid(87), keys.fid(88), keys.fid(89)
NODES = {KEYREC: ({"kind": "KeyConnection", "service": "Acme"}, P), OAUTHREC: ({"kind": "OAuthConnection", "service": "Acme"}, P),
         THEIRS: ({"kind": "KeyConnection", "service": "Acme"}, OTHER), PLAIN: ({"kind": "Thing"}, P)}

ROWS = set()                                 # (kind, src, dst) the lift rows let through (core_write_rule_lift, stubbed)


class Cur:
    """a stub cursor: the shared collection SHARED has a see holder OTHER (not the person's own); NODES are the records the
    caller may change, with their maker; every write is kept"""
    def __init__(s): s.sql = []; s.r = None
    def transaction(s):                         # the savepoint the write rules' question takes (writerules.ask)
        import contextlib
        return contextlib.nullcontext()
    def execute(s, q, a=()):
        s.sql.append((q, a))
        if "core_write_rule_lift" in q: s.r = [((a[0], a[1], a[2]) in ROWS,)]                 # writerules.says: the rows' answer
        elif "FROM node WHERE id" in q: s.r = [(json.dumps(NODES[a[0]][0]), NODES[a[0]][1])] if a[0] in NODES else []
        elif "core_may_change" in q: s.r = [(True,)]
        elif "FROM closure" in q: s.r = []
        elif "SELECT DISTINCT src FROM link" in q: s.r = [(OTHER,)]
        else: s.r = []
        return s
    def fetchone(s): return s.r[0] if s.r else None
    def fetchall(s): return s.r


def connector(m="c", e=INVITED, p=P):
    context.AGENT.v, context.AGENT.limited, context.AGENT.elevated = context.CONNECTOR_CLAIM, P, None
    context.AGENT.cred = ("c", {"p": p, "m": m, "e": e, "u": "sub-81"})


def cookie():
    context.AGENT.v, context.AGENT.limited, context.AGENT.elevated = context.BROWSER_CLAIM, P, None
    context.AGENT.cred = ("s", {"p": P, "m": "c", "e": INVITED, "u": "sub-81"})


def gate(invited, role):
    admit.listed = lambda addr, sub: invited and addr == INVITED
    step_up.role_holder = lambda p: role and p == P


def refused(f):
    try: f(); return False
    except errors.Fail as x: return x.status == 403 and x.msg == budget.OPEN_OUT


def guard(a, files=None, refs=None):           # files: unused since lifts-delete (the rows decide; "connector" is the class)
    c, refs = Cur(), {} if refs is None else refs
    return lambda: budget.open_guard(c, P, a, refs)


FILE = {"op": "link", "src": NODE, "dst": SHARED, "kind": "in"}
config.CFG = config.CFG or {}
real_listed, real_role = admit.listed, step_up.role_holder

# --- an invited connector holding the operator's role ------------------------------------------------------------------------
gate(True, True); connector()
fil = context.fenced(P) and context.connector_files(P)
C.add("invited connector with the role: open_may_step_up holds (the gate reused, not copied)", step_up.open_may_step_up(P, INVITED, "sub-81") is True)
C.add("invited connector with the role: still fenced (budget holds) but connector_files lifts filing", context.fenced(P) is True and fil is True)
C.add("invited connector with the role: never elevated (elevated_for false, so core_is_operator does not count it)", context.elevated_for(P) is False and context.AGENT.elevated is None)
refs = {}; ROWS.add((5, NODE, SHARED))
C.add("the rows let a filing through: not refused", not refused(guard(FILE, fil, refs)))
C.add("the filing is kept for connector_record", refs.get(budget.FILED) == [(NODE, SHARED)])
ROWS.clear()
C.add("the rows say no: the filing into a shared collection is refused (OPEN_OUT)", refused(guard(FILE, fil)))
c = Cur(); budget.connector_record(c, P, refs[budget.FILED])
facts = [a for q, a in c.sql if "INSERT INTO fact" in q and "'connector'" in q]
C.add("connector_record writes one «connector» fact, as the operator, then sets the caller back",
      len(facts) == 1 and '"via": "connector"' in facts[0][1] and SHARED in facts[0][1]
      and c.sql[0][1] == (keys.OPERATOR,) and c.sql[-1][1] == (P,))
c = Cur(); budget.connector_record(c, P, None)
C.add("no filing: connector_record writes nothing", c.sql == [])
for kind in ("member", "see", "change"):
    C.add("invited connector with the role: a %s link to another holder stays refused (OPEN_OUT)" % kind,
          refused(guard({"op": "link", "src": OTHER, "dst": SHARED, "kind": kind}, fil)))
C.add("invited connector with the role: a node in another key space stays refused (OPEN_OUT)",
      refused(guard({"op": "node", "body": {}, "space": OTHER}, fil)))
try: budget.no_limited("claim"); q = False
except errors.Fail: q = True
C.add("invited connector with the role: the queues still refuse it (no_limited)", q)
C.add("a connector token naming another person lifts nothing", (connector(p=OTHER), context.connector_files(P))[1] is False)
C.add("a connector token of an allow-list person (m a) is not this path", (connector(m="a"), context.connector_files(P))[1] is False)

# --- connectors that fail open_may_step_up ------------------------------------------------------------------------------------
for why, inv, role in (("without the role", True, False), ("not invited or named", False, True), ("neither", False, False)):
    gate(inv, role); connector()
    fil = context.fenced(P) and context.connector_files(P)
    C.add("connector %s: connector_files false" % why, fil is False)
    C.add("connector %s: filing into a shared collection still refused (OPEN_OUT)" % why, refused(guard(FILE, fil)))
admit.listed, step_up.role_holder = (lambda addr, sub: False), (lambda p: False)
connector()
C.add("any fault in the gate (both reads false): fails closed", context.connector_files(P) is False)

# --- a cookie session is unchanged --------------------------------------------------------------------------------------------
gate(True, True); cookie()
C.add("cookie open session (invited, with the role, not stepped up): connector_files false, still fenced",
      context.connector_files(P) is False and context.fenced(P) is True)
C.add("cookie open session: filing into a shared collection still refused until it steps up", refused(guard(FILE, context.connector_files(P))))
context.AGENT.elevated = P
C.add("cookie open session stepped up: unfenced as before (step 72.3)", context.fenced(P) is False)


# --- the broker's see on a connection the person made (own_keys._door_save, own_apps.oauth_page)------------------------------------
real_id = calls.broker_identity
calls.broker_identity = lambda: BID
gate(False, False); cookie()
C.add("open cookie session: fenced (signin.session_caller sets AGENT.limited)", context.fenced(P) is True)
def see(src, dst): return {"op": "link", "src": src, "dst": dst, "kind": "see"}
ROWS.add((2, BID, KEYREC))
refs = {}
C.add("the rows let the broker's see through: not refused, and no filing kept", not refused(guard(see(BID, KEYREC), None, refs)) and budget.FILED not in refs)
C.add("the same see by kind number 2: the same answer", not refused(guard(dict(see(BID, KEYREC), kind=2))))
C.add("a see the rows do not name stays refused", refused(guard(see(BID, THEIRS))))
C.add("a member link from another holder stays refused", refused(guard({"op": "link", "src": OTHER, "dst": KEYREC, "kind": "member"})))
C.add("the team share stays refused", refused(guard(see(SHARED, KEYREC))))
C.add("a link to its own group is never asked of the rows", not refused(guard(see(P, KEYREC))))
C.add("LIFTS and its predicates are gone: the rows are the one place", not any(hasattr(m, n) for f, m in list(sys.modules.items()) if f.startswith("core.api.") for n in ("LIFTS", "lift_filing", "lift_own_see", "lifted_see", "held_by_identity")))


class Page:
    def send(s, st, obj=None, ctype=None, raw=b"", headers=()): s.status, s.text = st, raw.decode() if raw else ""


def fenced_write(me, ops):                     # S.write's own fence: open_guard on every op as the open session, then kept
    c, refs = Cur(), {}
    for a in ops: budget.open_guard(c, str(me), a, refs)
    KEPT.append(ops)


KEPT, real_write, real_sees = [], batch.write, own_keys.broker_sees
batch.write, own_keys.broker_sees = fenced_write, (lambda me, b, r: False)
def again(why="", chosen="me"): return ("again", why)
def save(who, rid=KEYREC, opts=()):
    KEPT.clear(); h = Page()
    bk = lambda path, body: (200, {"status": "connected", "title": "Acme", "checked": True})
    return h, own_keys._door_save(h, again, P, rid, bk, BID, list(opts), "made-up-key", who, "f" * 64)
h, r = save("me")
C.add("open session connects a key «Only me»: the broker see link is written",
      KEPT == [[{"op": "link", "src": BID, "dst": KEYREC, "kind": "see"}]])
C.add("open session connects a key «Only me»: the page reports success", getattr(h, "status", None) == 200 and "Acme is connected" in h.text
      and "couldn't save" not in h.text)
h, r = save(SHARED, opts=[(SHARED, "Team")])
C.add("open session sharing with a group: connected for itself, the team share refused by the fence",
      len(KEPT) == 1 and "for you only" in h.text)
h, r = save("me", rid=THEIRS)
C.add("open session: the page refuses a broker see on a connection it does not own (nothing written)",
      KEPT == [] and r == ("again", "We couldn't save your choice. Nothing was saved. Try again."))
batch.write, own_keys.broker_sees, calls.broker_identity = real_write, real_sees, real_id
admit.listed, step_up.role_holder = real_listed, real_role
context.AGENT.v = context.AGENT.limited = context.AGENT.elevated = context.AGENT.cred = None
C.done("connector_fence")

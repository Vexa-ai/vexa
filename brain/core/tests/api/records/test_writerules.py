"""the declared write rules, offline (no database): the session's class and the shadow's counters.
  1 session_class: each class from what brain-api established, and the order when two hold;
  2 tx() states the class in the statement that states the caller, once; nobody is stated as nobody, which the database refuses;
  3 nothing a caller, a tool or a package sends sets it: ops, a tool's name, its arguments and the session header leave it as it was;
    shared/checks/gates/codegate is red on any other place in brain-api that names the setting, and no core/sql function sets it;
  4 heard(): only the shadow's own notice is counted; one line the first time, then only the count; seen() for /readyz;
  5 open_guard's refusal: the same 403 whatever the rules answer, also when the question itself fails; counted only when the rules
    would let the link through;
  6 lifts-rows: a link the lift rows let through passes the fence, and nothing more is asked or counted; a lift row that says no, no
    lift row and a failed question all leave the refusal as it was; a refusal the rules agree with is covered (coverage(), /readyz
    write_rules_coverage).
  lifts-rows also: a connector is "connector" only while it passes connector_files; the class is read before a pool slot is held."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import budget
from core.api.records import keys
from core.api.records import operations
from core.api.records import settings
from core.api.records import write_rules
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.request import transaction
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import contextlib, glob, importlib.machinery, importlib.util, io, os, re, sys, tempfile
settings.core_setting = lambda k: None   # no class enforced: the settings read needs a database
import json
import psycopg

C = client.Checks()
ROOT = BRAIN
P, Q = keys.fid(91), keys.fid(92)
COOKIE, CONN = ("s", {"p": P}), ("c", {"p": P, "m": "c"})


def state(cause=None, bound=None, limited=None, elevated=None, cred=None, tool=None, session=None):
    context.LOCAL.cause = cause
    context.AGENT.bound, context.AGENT.limited, context.AGENT.elevated, context.AGENT.cred = bound, limited, elevated, cred
    context.AGENT.tool, context.AGENT.session = tool, session


# 1 · the class (connector_files, the step-up test, stands in here: passing; lifts-rows checks failing below)
real_files, context.connector_files = context.connector_files, (lambda caller: True)
for want, kw in (("plain", {}), ("plain", dict(cred=COOKIE)), ("open", dict(limited=P, cred=COOKIE)), ("open", dict(limited=P)),
                 ("connector", dict(limited=P, cred=CONN)), ("plain", dict(cred=CONN)), ("open", dict(limited=P, cred=("c", {"p": P, "m": "t"}))), ("elevated", dict(elevated=P)),
                 ("elevated", dict(limited=P, elevated=P, cred=COOKIE)), ("task", dict(bound="2026-12-15T00:00:00Z")),
                 ("task", dict(bound="x", limited=P)), ("automation", dict(cause="a")), ("automation", dict(cause="a", bound="x", limited=P))):
    state(**kw); C.add("1 %s from %s" % (want, kw or "nothing set"), context.session_class(P) == want, context.session_class(P))
state(limited=P, elevated=P, cred=CONN)
C.add("1 a transaction as someone else than the request's caller is plain", context.session_class(Q) == "plain", context.session_class(Q))
context.connector_files = lambda caller: False
state(limited=P, cred=CONN)
C.add("1 lifts-rows: a connector that fails the step-up test is open, never connector", context.session_class(P) == "open", context.session_class(P))
context.connector_files = real_files
state(limited=P, cred=CONN)
C.add("1 lifts-rows: the real step-up test with no request agent claim: open", context.session_class(P) == "open", context.session_class(P))
context.connector_files = lambda caller: True


# 2 · tx
class Conn:
    def __init__(s): s.sql = []
    def execute(s, q, a=()): s.sql.append((q, a)); return s
    @contextlib.contextmanager
    def transaction(s): yield
class Slot:
    last = None
    def __enter__(s): Slot.last = Conn(); return Slot.last
    def __exit__(s, *a): return None
real, postgres.Slot = postgres.Slot, Slot


def said(caller):
    """the class and the caller tx() stated, how many statements stated one, and whether it was this caller"""
    with transaction.tx(caller): pass
    hits = [json.loads(a[0]) for q, a in Slot.last.sql if "core_act(" in q]
    if not hits: return None, 0, False
    return "%s:%s" % (hits[0]["class"], hits[0].get("caller")), len(hits), hits[0].get("caller") == caller


state(limited=P, cred=COOKIE)
C.add("2 an open session: «open:<caller>», once, with the caller", said(P) == ("open:" + P, 1, True), said(P))
order = []
real_class, real_slot = context.session_class, postgres.Slot
class Watch(Slot):
    def __enter__(s): order.append("slot"); return Slot.__enter__(s)
context.session_class = lambda caller: order.append("class") or real_class(caller)
postgres.Slot = Watch
said(P)
context.session_class, postgres.Slot = real_class, real_slot
C.add("2 lifts-rows: the class is read before a pool slot is held, once", order == ["class", "slot"], order)
C.add("2 lifts-rows: the transaction's class is kept for open_guard (class_now), not read again", context.AGENT.klass == (P, "open") and context.class_now(P) == "open", context.AGENT.klass)
C.add("2 lifts-rows: for another caller class_now reads it again", context.class_now(Q) == "plain", context.class_now(Q))
C.add("2 as another identity in the same request: plain, naming that one", said(Q) == ("plain:" + Q, 1, True), said(Q))
C.add("2 as nobody: no caller is stated", said(None) == ("plain:None", 1, True), said(None))

# 3 · nobody else sets it
state(limited=P, cred=COOKIE); was = said(P)
state(limited=P, cred=COOKIE, tool="elevated", session="elevated:" + P)
C.add("3 a tool's name and the tool session leave the class as it was", said(P) == was, said(P))
fields = {f for v in operations.OP_FIELDS.values() for f in (v if not isinstance(v, dict) else v)}
C.add("3 no write operation has a field for the class", not {"class", "core.class", "session_class"} & {str(f) for f in fields}, sorted(map(str, fields)))
loader = importlib.machinery.SourceFileLoader("codegate", os.path.join(ROOT, "shared/checks/gates/codegate"))
spec = importlib.util.spec_from_loader("codegate", loader); G = importlib.util.module_from_spec(spec); loader.exec_module(G)
own = G.own_modules()
hit = lambda path: [w for _, w in G.scan(path, own) if "core_act" in w or "core.class" in w]
with tempfile.TemporaryDirectory() as d:
    kept, G.ROOT = G.ROOT, d
    os.makedirs(os.path.join(d, "core", "api", "request")); os.makedirs(os.path.join(d, "core", "api", "tools"))
    f = os.path.join(d, "core", "api", "tools", "session.py"); body = "def tx(c):\n    c.execute(\"SELECT core_act('{}')\")\n"
    open(f, "w").write(body)
    C.add("3 codegate: said in another module is red", len(hit(f)) == 1, hit(f))
    f = os.path.join(d, "core", "api", "request", "transaction.py")
    open(f, "w").write(body); one = hit(f)
    open(f, "w").write(body + "    c.execute(\"SELECT core_act('{}')\")\n"); two = hit(f)
    open(f, "w").write(body.replace("def tx", "def other")); other = hit(f)
    C.add("3 codegate: tx() once is fine; twice, or in another function of transaction.py, is red", (len(one), len(two), len(other)) == (0, 1, 1), (one, two, other))
    G.ROOT = kept
C.add("3 codegate: brain-api as it is says it in tx() only", all(not hit(f) for f in glob.glob(os.path.join(ROOT, "core", "api", "**", "*.py"), recursive=True)))
setter = re.compile(r"set_config\(\s*'core\.class'|SET\s+(LOCAL\s+|SESSION\s+)?\"?core\"?\.\"?class", re.I)
C.add("3 no core/sql function sets it", not [f for f in glob.glob(os.path.join(ROOT, "core", "sql", "*.sql")) if setter.search(open(f).read())])


# 4 · the counters
class D:
    def __init__(s, m): s.message_primary = m
write_rules.SEEN.clear(); err = io.StringIO()
N = "write-rule class=open kind=5 op=add rules=allow core=refuse"
with contextlib.redirect_stderr(err):
    for m in (N, N, N.replace("kind=5", "kind=2"), "order fill: x", N + " and more", "x " + N, None, ""): write_rules.heard(D(m))
    write_rules.heard(object())
C.add("4 the shadow's notices are counted, nothing else", write_rules.seen() == [
    {"class": "open", "kind": 5, "op": "add", "rules": "allow", "actual": "refuse", "by": "link_rights", "n": 2},
    {"class": "open", "kind": 2, "op": "add", "rules": "allow", "actual": "refuse", "by": "link_rights", "n": 1}], write_rules.seen())
write_rules.SEEN.clear()
with contextlib.redirect_stderr(io.StringIO()): write_rules.heard(D("write-rule class=open kind=5 op=add error=22023"))
C.add("4 a rule that failed is counted as an error", [(x["rules"], x["actual"], x["by"], x["n"]) for x in write_rules.seen()] == [("error:22023", "unknown", "rules", 1)], write_rules.seen())
lines = [json.loads(x) for x in err.getvalue().splitlines()]
C.add("4 one line the first time each is seen, with no id", len(lines) == 2 and all(set(x["write_rule"]) == {"class", "kind", "op", "rules", "actual", "by"} for x in lines), lines)


# 5 · open_guard
class Cur:
    """the rules answer `says`; everything else as an open person meets it: OTHER holds the collection"""
    def __init__(s, says): s.says, s.asked = says, 0
    def execute(s, q, a=()):
        if "core_may(" in q:
            s.asked += 1
            if isinstance(s.says, Exception): raise s.says
            s.r = [(s.says,)]
        elif "core_may_change" in q: s.r = [(True,)]
        elif "SELECT DISTINCT src FROM link" in q: s.r = [(Q,)]
        else: s.r = []
        return s
    def fetchone(s): return s.r[0] if s.r else None
    @contextlib.contextmanager
    def transaction(s): yield                         # the savepoint writerules.ask takes
    def fetchall(s): return s.r


def guard(says, op):
    write_rules.SEEN.clear(); c = Cur(says)
    with contextlib.redirect_stderr(io.StringIO()):
        try: budget.open_guard(c, P, op, {}); out = "let through"
        except errors.Fail as f: out = (f.status, str(f), f.extra)
    return out, c.asked, write_rules.seen()


state(limited=P, cred=COOKIE)
GRANT, FILE = {"op": "link", "src": Q, "dst": P, "kind": "see"}, {"op": "link", "src": P, "dst": keys.fid(93), "kind": "in"}
MAKE = {"op": "node", "space": Q}
for name, op, kind, does in (("a see grant to another", GRANT, 2, "add"), ("filing where another reads", FILE, 5, "add"), ("a record in another's names", MAKE, 0, "make")):
    none = guard(False, op)
    C.add("5 %s: refused, the database's decision asked once; it refuses too, nothing counted" % name, none[0][0] == 403 and none[1:] == (1, []), none)
    let = guard(True, op)
    C.add("5 %s: rules that would allow: the same refusal, counted by open_guard" % name, let[0] == none[0] and let[2] == [
        {"class": "open", "kind": kind, "op": does, "rules": "allow", "actual": "refuse", "by": "open_guard", "n": 1}], let)
    bad = guard(psycopg.errors.UndefinedFunction("no such function"), op)
    C.add("5 %s: the question fails: the same refusal, the failure counted" % name, bad[0] == none[0] and bad[2] == [
        {"class": "open", "kind": kind, "op": does, "rules": "error:42883", "actual": "refuse", "by": "open_guard", "n": 1}], bad)
mine = guard(True, {"op": "link", "src": P, "dst": P, "kind": "see"})
C.add("5 a link the fence lets through asks nothing here (link_rights judges it)", mine == ("let through", 0, []), mine)
state(limited=P, cred=CONN); context.AGENT.klass = None
C.add("5 a connector's refusal is counted as connector", guard(True, GRANT)[2][0]["class"] == "connector", guard(True, GRANT)[2])

class Said(Exception):
    sqlstate = "42501"
    def __init__(s, detail): s.diag = type("D", (), {"message_detail": detail})
write_rules.SEEN.clear(); write_rules.stricter("open", Said("it needs the right to change both ends"), budget.OPEN_OUT); plain = write_rules.seen()
with contextlib.redirect_stderr(io.StringIO()): write_rules.stricter("open", Said(budget.OPEN_OUT), budget.OPEN_OUT)
C.add("5 the database refuses for the fence's reason what the fence let through: counted; any other refusal is not", plain == [] and write_rules.seen() == [
    {"class": "open", "kind": -1, "op": "add", "rules": "refuse", "actual": "allow", "by": "open_guard", "n": 1}], write_rules.seen())

# 6 · lifts-rows: the lift rows alone decide an exception from the fence
state(limited=P, cred=COOKIE); context.AGENT.klass = None
class LiftCur(Cur):
    """the lift rows answer `lift`; the rules beside a refusal answer `says`"""
    def __init__(s, lift, says): super().__init__(says); s.lift = lift
    def execute(s, q, a=()):
        if "core_write_rule_lift" not in q: return super().execute(q, a)
        if isinstance(s.lift, Exception): raise s.lift
        s.r = [(s.lift,)]; return s


def lift(answer, says=False):
    write_rules.SEEN.clear(); write_rules.COVER.clear(); c = LiftCur(answer, says)
    try:
        with contextlib.redirect_stderr(io.StringIO()): budget.open_guard(c, P, GRANT, {}); out = "let through"
    except errors.Fail as f: out = (f.status, str(f), f.extra)
    return out, c.asked, write_rules.seen(), write_rules.coverage()
for says in (True, False, None):
    C.add("6 a lift row lets it through: nothing more is asked or counted (rules %s)" % says, lift(True, says) == ("let through", 0, [], []), lift(True, says))
refusal = guard(False, GRANT)[0]
for name, answer in (("a lift row that says no", False), ("no lift row", None), ("a question that fails", psycopg.errors.UndefinedFunction("no such function"))):
    got = lift(answer)
    C.add("6 %s: refused as without lifts, covered as refuse/refuse" % name, got == (refusal, 1, [], [
        {"class": "open", "kind": 2, "rules": "refuse", "actual": "refuse", "n": 1}]), got)
write_rules.COVER.clear(); guard(False, GRANT)
C.add("6 the fence's refusal with rules that agree is covered as refuse/refuse", write_rules.coverage() == [{"class": "open", "kind": 2, "rules": "refuse", "actual": "refuse", "n": 1}], write_rules.coverage())
write_rules.SEEN.clear(); write_rules.COVER.clear(); state(); postgres.Slot = real; context.connector_files = real_files
C.done("writerules")

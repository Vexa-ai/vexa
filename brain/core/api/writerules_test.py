"""the declared write rules, offline (no database): the session's class and the shadow's counters.
  1 session_class: each class from what brain-api established, and the order when two hold;
  2 tx() sets core.class to "<class>:<caller>" in the statement that sets the caller; as nobody it is empty;
  3 nothing a caller, a tool or a package sends sets it: ops, a tool's name, its arguments and the session header leave it as it was;
    shared/checks/gates/codegate is red on any other place in brain-api that names the setting, and no core/sql function sets it;
  4 heard(): only the shadow's own notice is counted; one line the first time, then only the count; seen() for /readyz;
  5 open_guard's refusal: the same 403 whatever the rules answer, also when the question itself fails; counted only when the rules
    would let the link through;
  6 lifts-rows: a link the lift rows let through passes the fence, and nothing more is asked or counted; a lift row that says no, no
    lift row and a failed question all leave the refusal as it was; a refusal the rules agree with is covered (coverage(), /readyz
    write_rules_coverage).
  lifts-rows also: a connector is "connector" only while it passes connector_files; the class is read before a pool slot is held."""
import contextlib, glob, importlib.machinery, importlib.util, io, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import Checks, fid
import server as S
S.core_setting = lambda k: None   # no class enforced: the settings read needs a database
import json
import psycopg, writerules as W

C = Checks()
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
P, Q = fid(91), fid(92)
COOKIE, CONN = ("s", {"p": P}), ("c", {"p": P, "m": "c"})


def state(cause=None, bound=None, limited=None, elevated=None, cred=None, tool=None, session=None):
    S.worker.LOCAL.cause = cause
    S.AGENT.bound, S.AGENT.limited, S.AGENT.elevated, S.AGENT.cred = bound, limited, elevated, cred
    S.AGENT.tool, S.AGENT.session = tool, session


# 1 · the class (connector_files, the step-up test, stands in here: passing; lifts-rows checks failing below)
real_files, S.connector_files = S.connector_files, (lambda caller: True)
for want, kw in (("plain", {}), ("plain", dict(cred=COOKIE)), ("open", dict(limited=P, cred=COOKIE)), ("open", dict(limited=P)),
                 ("connector", dict(limited=P, cred=CONN)), ("plain", dict(cred=CONN)), ("open", dict(limited=P, cred=("c", {"p": P, "m": "t"}))), ("elevated", dict(elevated=P)),
                 ("elevated", dict(limited=P, elevated=P, cred=COOKIE)), ("task", dict(bound="2026-12-15T00:00:00Z")),
                 ("task", dict(bound="x", limited=P)), ("automation", dict(cause="a")), ("automation", dict(cause="a", bound="x", limited=P))):
    state(**kw); C.add("1 %s from %s" % (want, kw or "nothing set"), S.session_class(P) == want, S.session_class(P))
state(limited=P, elevated=P, cred=CONN)
C.add("1 a transaction as someone else than the request's caller is plain", S.session_class(Q) == "plain", S.session_class(Q))
S.connector_files = lambda caller: False
state(limited=P, cred=CONN)
C.add("1 lifts-rows: a connector that fails the step-up test is open, never connector", S.session_class(P) == "open", S.session_class(P))
S.connector_files = real_files
state(limited=P, cred=CONN)
C.add("1 lifts-rows: the real step-up test with no request agent claim: open", S.session_class(P) == "open", S.session_class(P))
S.connector_files = lambda caller: True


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
real, S.Slot = S.Slot, Slot


def said(caller):
    """what tx() set core.class to, and how many statements named it"""
    with S.tx(caller): pass
    hits = [(q, a) for q, a in Slot.last.sql if "'core.class'" in q]
    if not hits: return None, 0, False
    q, a = hits[0]
    given = dict(zip(re.findall(r"set_config\('([^']+)', %s", q), a, strict=True))   # each setting the statement takes, by its name
    return given["core.class"], len(hits), given.get("core.caller") == caller


state(limited=P, cred=COOKIE)
C.add("2 an open session: «open:<caller>», once, with the caller", said(P) == ("open:" + P, 1, True), said(P))
order = []
real_class, real_slot = S.session_class, S.Slot
class Watch(Slot):
    def __enter__(s): order.append("slot"); return Slot.__enter__(s)
S.session_class = lambda caller: order.append("class") or real_class(caller)
S.Slot = Watch
said(P)
S.session_class, S.Slot = real_class, real_slot
C.add("2 lifts-rows: the class is read before a pool slot is held, once", order == ["class", "slot"], order)
C.add("2 lifts-rows: the transaction's class is kept for open_guard (class_now), not read again", S.AGENT.klass == (P, "open") and S.class_now(P) == "open", S.AGENT.klass)
C.add("2 lifts-rows: for another caller class_now reads it again", S.class_now(Q) == "plain", S.class_now(Q))
C.add("2 as another identity in the same request: plain, naming that one", said(Q) == ("plain:" + Q, 1, True), said(Q))
C.add("2 as nobody: empty", said(None) == ("", 1, True), said(None))

# 3 · nobody else sets it
state(limited=P, cred=COOKIE); was = said(P)
state(limited=P, cred=COOKIE, tool="elevated", session="elevated:" + P)
C.add("3 a tool's name and the tool session leave the class as it was", said(P) == was, said(P))
fields = {f for v in S.OP_FIELDS.values() for f in (v if not isinstance(v, dict) else v)}
C.add("3 no write operation has a field for the class", not {"class", "core.class", "session_class"} & {str(f) for f in fields}, sorted(map(str, fields)))
loader = importlib.machinery.SourceFileLoader("codegate", os.path.join(ROOT, "shared/checks/gates/codegate"))
spec = importlib.util.spec_from_loader("codegate", loader); G = importlib.util.module_from_spec(spec); loader.exec_module(G)
own = G.own_modules()
hit = lambda path: [w for _, w in G.scan(path, own) if "core.class" in w]
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "toolsession.py"); open(f, "w").write("def run(c): c.execute(\"SELECT set_config('core.class', 'plain:x', true)\")\n")
    C.add("3 codegate: the setting named in another module is red", len(hit(f)) == 1, hit(f))
    f = os.path.join(d, "server.py"); body = "def tx(c):\n    c.execute(\"SELECT set_config('core.class', 'a', true)\")\n"
    open(f, "w").write(body); one = hit(f)
    open(f, "w").write(body + "    c.execute(\"SELECT set_config('core.class', 'b', true)\")\n"); two = hit(f)
    open(f, "w").write(body.replace("def tx", "def other")); other = hit(f)
    C.add("3 codegate: tx() once is fine; twice, or in another function of server.py, is red", (len(one), len(two), len(other)) == (0, 1, 1), (one, two, other))
C.add("3 codegate: brain-api as it is names it in tx() only", all(not hit(f) for f in glob.glob(os.path.join(ROOT, "core", "api", "*.py")) if not f.endswith("_test.py")))
setter = re.compile(r"set_config\(\s*'core\.class'|SET\s+(LOCAL\s+|SESSION\s+)?\"?core\"?\.\"?class", re.I)
C.add("3 no core/sql function sets it", not [f for f in glob.glob(os.path.join(ROOT, "core", "sql", "*.sql")) if setter.search(open(f).read())])


# 4 · the counters
class D:
    def __init__(s, m): s.message_primary = m
W.SEEN.clear(); err = io.StringIO()
N = "write-rule class=open kind=5 op=add rules=allow core=refuse"
with contextlib.redirect_stderr(err):
    for m in (N, N, N.replace("kind=5", "kind=2"), "order fill: x", N + " and more", "x " + N, None, ""): W.heard(D(m))
    W.heard(object())
C.add("4 the shadow's notices are counted, nothing else", W.seen() == [
    {"class": "open", "kind": 5, "op": "add", "rules": "allow", "actual": "refuse", "by": "link_rights", "n": 2},
    {"class": "open", "kind": 2, "op": "add", "rules": "allow", "actual": "refuse", "by": "link_rights", "n": 1}], W.seen())
W.SEEN.clear()
with contextlib.redirect_stderr(io.StringIO()): W.heard(D("write-rule class=open kind=5 op=add error=22023"))
C.add("4 a rule that failed is counted as an error", [(x["rules"], x["actual"], x["by"], x["n"]) for x in W.seen()] == [("error:22023", "unknown", "rules", 1)], W.seen())
lines = [json.loads(x) for x in err.getvalue().splitlines()]
C.add("4 one line the first time each is seen, with no id", len(lines) == 2 and all(set(x["write_rule"]) == {"class", "kind", "op", "rules", "actual", "by"} for x in lines), lines)


# 5 · open_guard
class Cur:
    """the rules answer `says`; everything else as an open person meets it: OTHER holds the collection"""
    def __init__(s, says): s.says, s.asked = says, 0
    def execute(s, q, a=()):
        if "core_write_rule_says" in q:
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
    W.SEEN.clear(); c = Cur(says)
    with contextlib.redirect_stderr(io.StringIO()):
        try: S.open_guard(c, P, op, {}); out = "let through"
        except S.Fail as f: out = (f.status, str(f), f.extra)
    return out, c.asked, W.seen()


state(limited=P, cred=COOKIE)
GRANT, FILE = {"op": "link", "src": Q, "dst": P, "kind": "see"}, {"op": "link", "src": P, "dst": fid(93), "kind": "in"}
for name, op, kind in (("a see grant to another", GRANT, 2), ("filing where another reads", FILE, 5)):
    none = guard(None, op)
    C.add("5 %s: refused, the rules asked once, nothing counted without a rule" % name, none[0][0] == 403 and none[1:] == (1, []), none)
    C.add("5 %s: rules that refuse too: the same refusal, nothing counted" % name, guard(False, op) == none, guard(False, op))
    let = guard(True, op)
    C.add("5 %s: rules that would allow: the same refusal, counted by open_guard" % name, let[0] == none[0] and let[2] == [
        {"class": "open", "kind": kind, "op": "add", "rules": "allow", "actual": "refuse", "by": "open_guard", "n": 1}], let)
    bad = guard(psycopg.errors.UndefinedFunction("no such function"), op)
    C.add("5 %s: the question fails: the same refusal, the failure counted" % name, bad[0] == none[0] and bad[2] == [
        {"class": "open", "kind": kind, "op": "add", "rules": "error:42883", "actual": "refuse", "by": "open_guard", "n": 1}], bad)
mine = guard(True, {"op": "link", "src": P, "dst": P, "kind": "see"})
C.add("5 a link the fence lets through asks nothing here (link_rights judges it)", mine == ("let through", 0, []), mine)
state(limited=P, cred=CONN); S.AGENT.klass = None
C.add("5 a connector's refusal is counted as connector", guard(True, GRANT)[2][0]["class"] == "connector", guard(True, GRANT)[2])

# 6 · lifts-rows: the lift rows alone decide an exception from the fence
state(limited=P, cred=COOKIE); S.AGENT.klass = None
class LiftCur(Cur):
    """the lift rows answer `lift`; the rules beside a refusal answer `says`"""
    def __init__(s, lift, says): super().__init__(says); s.lift = lift
    def execute(s, q, a=()):
        if "core_write_rule_lift" not in q: return super().execute(q, a)
        if isinstance(s.lift, Exception): raise s.lift
        s.r = [(s.lift,)]; return s


def lift(answer, says=False):
    W.SEEN.clear(); W.COVER.clear(); c = LiftCur(answer, says)
    try:
        with contextlib.redirect_stderr(io.StringIO()): S.open_guard(c, P, GRANT, {}); out = "let through"
    except S.Fail as f: out = (f.status, str(f), f.extra)
    return out, c.asked, W.seen(), W.coverage()
for says in (True, False, None):
    C.add("6 a lift row lets it through: nothing more is asked or counted (rules %s)" % says, lift(True, says) == ("let through", 0, [], []), lift(True, says))
refusal = guard(None, GRANT)[0]
for name, answer in (("a lift row that says no", False), ("no lift row", None), ("a question that fails", psycopg.errors.UndefinedFunction("no such function"))):
    got = lift(answer)
    C.add("6 %s: refused as without lifts, covered as refuse/refuse" % name, got == (refusal, 1, [], [
        {"class": "open", "kind": 2, "rules": "refuse", "actual": "refuse", "n": 1}]), got)
W.COVER.clear(); guard(False, GRANT)
C.add("6 the fence's refusal with rules that agree is covered as refuse/refuse", W.coverage() == [{"class": "open", "kind": 2, "rules": "refuse", "actual": "refuse", "n": 1}], W.coverage())
W.SEEN.clear(); W.COVER.clear(); state(); S.Slot = real; S.connector_files = real_files
C.done("writerules")

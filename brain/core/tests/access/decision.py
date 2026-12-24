"""One decision for every link: what core_may answers is what a write gets, for every class of session, and what a session of an open person
may do is what the application's fence let it do.
  1 how the caller came in: stated once, read back, and refused when it is missing, unknown or contradicts itself
  2 a table of cases (class, kind, act, holder, target): the question and the write give one answer, and the write gives the answer of the
    application's own fence (fence below, as core/api/server.py's open_guard judges) followed by the database's rules
  3 a no says why, and says the same whether the record is hidden or not there
  4 a record in a group's names: only its members; for an open person only its own group's
  5 a join that both sides signed goes through, whatever session carries it, and leaves no other right behind"""
import itertools, json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
import uuid as U

w = World("core_decision"); C = Checks(); J = json.dumps
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9600, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
EVE, TOM = (w.person(9601 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("eve", "tom")))
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
OWN = w.run(EVE, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + EVE, J({"kind": "Group", "name": "eve's"})))[0][0]; w.link(EVE, EVE, OWN, MEMBER)
TEAM = new(TOM, {"kind": "Group", "name": "team"}); w.link(TOM, TOM, TEAM, MEMBER); w.join(TOM, EVE, TEAM); w.link(TOM, EVE, TEAM, SEE)
note = new(EVE, {"kind": "Note"}); shared = new(TOM, {"kind": "Note"}); w.link(TOM, TEAM, shared, CHANGE)
mine, inside, teams, above = (new(EVE, {"kind": "Collection", "name": n}) for n in ("mine", "inside", "team's", "above"))
w.link(EVE, OWN, mine, SEE); w.link(EVE, TEAM, teams, SEE); w.link(EVE, TEAM, above, SEE); w.link(EVE, inside, above, IN)
hidden = new(TOM, {"kind": "Note"}); nowhere = str(U.uuid4())
held = [(EVE, note, CHANGE), (OWN, note, SEE), (TEAM, note, SEE), (note, mine, IN)]
for s, d, k in held[1:]: w.link(EVE, s, d, k)
until = w.one("SELECT to_char(now() + interval '1 hour', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')")
SAID = {"plain": {}, "elevated": {}, "open": {}, "connector": {}, "task": {"until": until}, "automation": {"run": {"automation": note, "rev": 1, "item": note, "depth": 1}}}

def as_(cls, sql, args=(), who=EVE, keep=False):
    """one statement as a session of that class, rolled back unless keep -> its first value, or the error's code"""
    try:
        with w.app.transaction(force_rollback=not keep):
            w.app.execute("SELECT core_act(%s)", (J(dict(SAID[cls], caller=who, **{"class": cls})),))
            r = w.app.execute(sql, args)
            return r.fetchall()[0][0] if r.description else "%s" % (r.rowcount > 0)
    except psycopg.Error as e: return e.sqlstate

# 1
got = as_("task", "SELECT to_jsonb(core_context())")
C.add("1 what was stated is read back", got["caller"] == EVE and got["class"] == "task" and got["until"][:13] == until[:13], got)
bad = {"no caller": {"class": "plain"}, "no class": {"caller": EVE}, "an unknown class": {"caller": EVE, "class": "root"}, "an unknown field": {"caller": EVE, "class": "plain", "rights": "all"},
       "a task with no end": {"caller": EVE, "class": "task"}, "an end on another class": {"caller": EVE, "class": "plain", "until": until}, "an automation with no run": {"caller": EVE, "class": "automation"}}
def tried(sql, args=()):
    try:
        with w.app.transaction(force_rollback=True): w.app.execute(sql, args)
        return "taken"
    except psycopg.Error as e: return e.sqlstate
for name, x in bad.items(): C.add("1 %s is refused" % name, tried("SELECT core_act(%s)", (J(x),)) in ("42501", "22023"), tried("SELECT core_act(%s)", (J(x),)))
C.add("1 nothing stated: the question who is calling is refused", tried("SELECT core_context()") == "42501", tried("SELECT core_context()"))

# 2
own = {EVE, OWN}
def fence(cls, k, s, d):
    """open_guard's answer, from the tables as the owner reads them"""
    if cls not in ("open", "connector"): return True
    if cls == "connector" and k == IN: return True              # its lift: nothing here is held by the connections identity
    if k in (MEMBER, SEE, CHANGE): return s in own
    if k != IN: return True
    ts = [d] + [r[0] for r in w.rows("SELECT anc::text FROM closure WHERE node = %s AND kind = 5", (d,))]
    if not all(w.may(EVE, t, CHANGE) for t in ts): return False
    return not {r[0] for r in w.rows("SELECT src::text FROM link WHERE dst = ANY (%s::uuid[]) AND kind IN (2, 3) AND (until IS NULL OR until > now())", (ts,))} - own

# the answer of the laws alone is the answer to a session of no class, as the application's other callers have none
ADD, END = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
ASK = "SELECT (core_may(%s, %s, %s, %s)).allowed"
diff, wrong, n, yes, app, now = [], [], 0, 0, 0, 0
holders, targets = (EVE, OWN, TEAM, TOM, note, shared, ALL), (note, shared, hidden, mine, inside, teams, above, TEAM, OWN, TOM, nowhere)
for cls, k, s, d in itertools.product(SAID, (MEMBER, SEE, CHANGE, IN, 7, 110), holders, targets):
    if s == d: continue
    there = bool(w.rows("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k)))
    for op in ("end",) if there else ("add",):
        asked, wrote = as_(cls, ASK, (op, s, d, k)), as_(cls, END if op == "end" else ADD, (s, d, k)); n += 1
        if wrote == "False": continue                          # it may not see the link: nothing ended, nothing said
        if d == nowhere and wrote == "23503": wrote = "True"    # the right was there, the record was not
        done = wrote == "True"; yes += done
        if done != asked and wrote == "42501" or done and not asked: diff.append((cls, k, op, s, d, asked, wrote))
        if op == "add" and cls in ("open", "connector"):
            bare = as_("plain", ADD, (s, d, k)); want = bare in ("True", "23503") and fence(cls, k, s, d)
            app += want; now += done
            if want != done and wrote in ("True", "42501"): wrong.append((cls, k, s, d, bare, want, wrote))
C.add("2 the question and the write agree in all of %d cases, %d of them a yes" % (n, yes), not diff and yes > 60, diff[:4])
C.add("2 an open person's session gets the answer of the application's fence: %d writes it lets through, %d the database does" % (app, now), not wrong and app == now > 0, wrong[:4])
C.add("2 an open person shares with its own group and not with another's", as_("open", ASK, ("add", OWN, shared, SEE)) is True and as_("open", ASK, ("add", TOM, note, SEE)) is False
      and as_("plain", ASK, ("add", TOM, note, SEE)) is True, "")
C.add("2 making a right last longer is judged as giving it", as_("open", ASK, ("renew", TEAM, note, SEE)) is False and as_("open", ASK, ("end", TEAM, note, SEE)) is True, "")

# 3
why = lambda cls, *a: as_(cls, "SELECT (core_may(%s, %s, %s, %s)).reason", a)
C.add("3 a no says why", "its own group" in why("open", "add", TEAM, note, CHANGE) and why("plain", "add", TEAM, note, CHANGE) is None
      and "right to change" in (why("plain", "add", TEAM, OWN, MEMBER) or ""), (why("open", "add", TEAM, note, CHANGE), why("plain", "add", TEAM, OWN, MEMBER)))
C.add("3 a hidden record and one that is not there get one answer", why("plain", "add", EVE, hidden, SEE) == why("plain", "add", EVE, nowhere, SEE) == "not there, or not yours to do", why("plain", "add", EVE, hidden, SEE))
C.add("3 a hidden link too", why("plain", "end", TOM, hidden, CHANGE) == why("plain", "end", TOM, nowhere, CHANGE), "")
def told(s, d, k):
    try:
        with w.app.transaction(force_rollback=True): w.app.execute("SELECT core_act(%s)", (J({"caller": EVE, "class": "open"}),)); w.app.execute(ADD, (s, d, k))
    except psycopg.Error as e: return e.diag.message_detail
C.add("3 a refused write carries the reason", "its own group" in (told(TEAM, note, CHANGE) or ""), told(TEAM, note, CHANGE))
C.add("3 but not of somebody the caller may not see", told(TOM, note, SEE) == "not there, or not yours to do", told(TOM, note, SEE))

# 4
KEY = "SELECT created FROM core_node_space_key(%s, %s, %s)"
make = lambda cls, sp, key: as_(cls, KEY, (sp, key, J({"kind": "Note"})))
C.add("4 a member makes a record in the team's names; an open session only in its own group's", make("plain", TEAM, "a") is True and make("open", TEAM, "b") == "42501" and make("open", OWN, "c") is True,
      (make("plain", TEAM, "a"), make("open", TEAM, "b"), make("open", OWN, "c")))
C.add("4 a stranger makes none", as_("plain", KEY, (OWN, "d", "{}"), who=TOM) == "42501", "")
# 5
ZED = w.person(9640, J({"kind": "Person", "name": "zed"}))
for cls in ("plain", "open", "connector"):
    club = new(TOM, {"kind": "Group", "name": "club " + cls}); w.link(TOM, TOM, club, MEMBER)
    try:
        with w.app.transaction(): w.app.execute("SELECT core_act(%s)", (J(dict({"caller": ZED}, **{"class": cls})),)); w.app.execute("SELECT core_join(%s, %s, %s, %s)", (ZED, club, ZED, TOM)); r = "done"
    except psycopg.Error as e: r = str(e).split("\n")[0]
    C.add("5 a signed join in a session of class %s" % cls, r == "done" and w.one("SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 1)", (ZED, club))
          and not w.one("SELECT EXISTS (SELECT 1 FROM link WHERE dst = %s AND src = %s AND kind = 3)", (ZED, TOM)) and w.one("SELECT count(*) FROM core_pass") == 0, r)
finish("decision", C, "one decision, asked before every link and answered with its reason")

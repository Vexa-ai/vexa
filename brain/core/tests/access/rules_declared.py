"""write-rule rows declared at install (core/sql/packages/declarations.sql). No class is switched on here, so they decide nothing.
  1 a package declares write.rule:<class>:<op>:<link>:<holder>:<Kind> for a Kind its own setup declares: it lands, and
    core_write_rule_says reads it (own record of that kind: true; another kind: false);
  2 the probe: a package declaring a row on another package's Kind is refused, and the whole landing with it (23514);
  3 closed: elevated, an unknown holder or link, a value other than true, any other write.* key refuse the landing;
  4 uninstall (the setup ended) takes its rows away: no opinion again;
  5 the approval in the database: a write.rule key with no core_write_rule_yes row refuses the landing (42501)."""
import json, psycopg
from lib import *
import lib; lib.ELEVATE = True

J = json.dumps
su, app = fresh_db("core_write_rule_declared"); w = World("core_write_rule_declared", su, app); C = Checks()
OP = w.person(9801, J({"kind": "Person", "name": "operator"}))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(9802, J({"kind": "Person", "name": "ana"}))
LAND = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"
def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def decl(k, v=True): return {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": v}
def kind(n): return {"kind": "Kind", "shape": "Kind/1", "name": n, "fields": ["kind"]}
def setup(name, version, *filed):
    s = mk(OP, {"kind": "Setup", "name": name, "version": version, "holds": []})
    for b in filed: w.link(OP, mk(OP, b), s, IN)
    return s
def land(s):
    try: w.run(OP, LAND, (ALL, s)); return "done"
    except psycopg.Error as e: return e.sqlstate + " " + str(e).split("\n")[0]
def says(k, d, cls="open", who=A, src=None):
    with As(w.app, who) as c:
        c.execute("SELECT set_config('core.class', %s, true)", ("%s:%s" % (cls, who),))
        return c.execute("SELECT core_write_rule_says(%s, %s, %s, %s)", (k, src or who, d, True)).fetchone()[0]

ROW = "write.rule:open:add:see:any:Widget"
def yes(k): su.execute("INSERT INTO core_write_rule_yes (key, words) VALUES (%s, 'stand: the test says yes') ON CONFLICT DO NOTHING", (k,))
S0 = setup("Unasked", 1, kind("Thing"), decl("write.rule:open:add:see:any:Thing"))
r = land(S0)
C.add("5 no approval in the database: the landing refuses (42501)", r.startswith("42501"), r)
yes(ROW)
S1 = setup("Widgets", 1, kind("Widget"), decl(ROW))
r = land(S1)
C.add("1 a row on the setup's own Kind lands", r == "done", r)
C.add("1 core_declarations() names it", ROW in [k for (k,) in w.run(A, "SELECT key FROM core_declarations()")])
MINE, NOTE = w.node(A, 10, J({"kind": "Widget"})), w.node(A, 11, J({"kind": "Note"}))
C.add("1 the evaluator reads it: own Widget true, own record of another kind false", (says(2, MINE), says(2, NOTE)) == (True, False))
C.add("1 another class or op: no opinion", (says(2, MINE, cls="plain"), says(3, MINE)) == (None, None))
C.add("1 core_write_row itself stays empty (no row written)", w.one("SELECT count(*) FROM core_write_row") == 0)

S2 = setup("Thieves", 1, kind("Gadget"), decl("write.rule:open:add:see:any:Widget"))
r = land(S2)
C.add("2 probe: a row on another package's Kind refuses the landing", r.startswith("23514") and "same setup declares" in r, r)
C.add("2 probe: nothing of it landed", w.one("SELECT count(*) FROM landed WHERE setup = %s", (S2,)) == 0)

for k in ("write.rule:elevated:add:see:any:Gizmoe", "write.rule:open:add:see:everyone:Gizmoh", "write.rule:open:add:member:any:Gizmol",
          "write.rule:open:add:see:any:Gizmov"): yes(k)        # an approval never opens what the closed values refuse
for n, k, v in (("e", "write.rule:elevated:add:see:any:Gizmo", True), ("h", "write.rule:open:add:see:everyone:Gizmo", True),
                ("l", "write.rule:open:add:member:any:Gizmo", True), ("v", "write.rule:open:add:see:any:Gizmo", {"x": 1}),
                ("o", "write.other", True)):
    r = land(setup("Closed" + n, 1, kind("Gizmo" + n), decl(k.replace("Gizmo", "Gizmo" + n), v)))
    C.add("3 closed: %s refuses the landing" % k, r.startswith("23514"), r)

w.run(OP, "SELECT core_end(%s, 'person')", (S1,))
C.add("4 uninstalled: no opinion again", says(2, MINE) is None)

su.close(); app.close()
finish("rules_declared", C, "write-rule rows declared at install: own kinds only, closed values, shadow, gone at uninstall",
       {}, "core/sql; acts run as core_app, the stand superuser only reads")

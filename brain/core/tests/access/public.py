"""Publishing (core/sql/access/decision.sql): a grant FROM "all" (see or change, added or lengthened), or putting a node in a collection "all"
may see, is accepted only from a member of the operator group (the operator itself only as a member; a holder of change on the group node is
not one). Ending such a grant (unpublishing) follows the ordinary rules for ending a link. Grants between people are untouched."""
import psycopg
from lib import *
import lib; lib.ELEVATE = True   # these members act stepped up (core.elevated naming them); access/operator_role holds the unmarked side

w = World("core_public"); su = w.su; C = Checks()
run = w.run
LINK = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
LENGTHEN = "UPDATE link SET until = NULL WHERE src = %s AND dst = %s AND kind = %s"
UNLINK = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
def ok(name, caller, sql, params):
    try: r = run(caller, sql, params); C.add(name, r == 1, r)
    except psycopg.Error as e: C.add(name, False, "refused: " + str(e).split("\n")[0])
def ref(name, caller, sql, params): C.refused(name, lambda: run(caller, sql, params), "readable by everyone")

w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(2, "operator"); M = w.person(3, "member"); X = w.person(4, "change holder on the group"); O = w.person(5, "outsider")
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
with As(w.app, OP) as x: G = str(x.execute("SELECT id FROM core_node_key('operator:group', 'group')").fetchone()[0])
with As(w.app, OP) as x: kid = str(x.execute("SELECT core_key_id('operator:group')").fetchone()[0])
C.add("setup: the rule's group id is core_key_id('operator:group') keyed by the operator", G == kid, (G, kid))
w.link(OP, OP, G, MEMBER)                      # the first member, added by the group's creator while it has none
import json, datetime
w.must(M, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (M, json.dumps({"consent": "member", "group": G,
       "until": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()})))
w.run(OP, "SELECT core_member_add(%s, %s)", (M, G))   # a member adds a person who consented (the API's door)
w.link(OP, X, G, CHANGE)
def own(caller):
    with As(w.app, caller) as x: return str(x.execute("SELECT core_node_new('page')").fetchone()[0])
NO, NM, NX, NOP = own(O), own(M), own(X), own(OP)

ref("an outsider may not make its own node readable by everyone", O, LINK, (ALL, NO, SEE))
ref("an outsider may not give everyone change on its own node", O, LINK, (ALL, NO, CHANGE))
ok("an outsider still shares its node with one person (sharing with a person is not publishing)", O, LINK, (M, NO, SEE))
ok("the operator publishes its own node", OP, LINK, (ALL, NOP, SEE))
ok("a member of the operator group publishes its own node", M, LINK, (ALL, NM, SEE))
ref("a holder of change on the operator group node who is no member does not publish", X, LINK, (ALL, NX, SEE))
C.refused("a member may not publish a node it may not change (the right to change it is still needed)", lambda: run(M, LINK, (ALL, NO, SEE)), "may not add")
w.link(O, OP, NO, CHANGE)                      # the outsider lets the operator change its node; the operator publishes it
ok("the operator publishes a node it was given change on", OP, LINK, (ALL, NO, SEE))
ok("the outsider (change on its node) ends that grant: unpublishing follows the ordinary rules", O, UNLINK, (ALL, NO, SEE))
# putting a node `in` a collection "all" may see makes it readable by everyone too: held to the same rule
IN_ = 5
C1 = own(O); w.link(O, OP, C1, CHANGE); ok("the operator publishes the outsider's collection", OP, LINK, (ALL, C1, SEE))
N2, C2, C3 = own(O), own(O), own(O)
ref("an outsider may not put its node in a collection everyone may see", O, LINK, (N2, C1, IN_))
ok("an outsider still puts its node in a collection nobody else sees", O, LINK, (N2, C3, IN_))
ref("an outsider may not put a collection holding its node in one everyone may see", O, LINK, (C3, C1, IN_))
w.link(O, OP, C2, CHANGE); ok("the operator puts a collection in the public one", OP, LINK, (C2, C1, IN_))
ref("an outsider may not put its node in a collection inside one everyone may see", O, LINK, (N2, C2, IN_))
w.link(O, M, C1, CHANGE); NM2 = own(M)
ok("a member of the operator group puts its node in a collection everyone may see", M, LINK, (NM2, C1, IN_))
with As(su, OP) as x: x.execute("INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 day')", (ALL, NO))
ref("an outsider may not lengthen a grant from \"all\" on its node", O, LENGTHEN, (ALL, NO, SEE))
ok("the operator may lengthen it", OP, LENGTHEN, (ALL, NO, SEE))
C.refused("no caller at all is refused", lambda: run(None, LINK, (ALL, NO, CHANGE)), "")
finish("public", C, "publishing: only the operator group grants \"all\"; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "plain SQL by core_app with the caller in core.caller; the operator named in core_operator_id; one group at core_key_id('operator:group')")

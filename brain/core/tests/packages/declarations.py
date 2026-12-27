"""declarations (core/sql/packages/declarations.sql). The empty brain is only its owner, and the core reads no record a package
wrote except what a landing copies. A Setup landed on "all" declares what brain-api serves and how a new account starts: each
GlobalDeclaration/1 it carries is copied into landed_decl at the landing, and the core reads them only through
core_declarations(). The landing rules: one setup a key (another setup's key refuses the landing; a newer version of the same
setup replaces its own and drops what it no longer carries), every node id a declaration names is carried by the same setup, a
host (web.host:<hostname>) is never one of the brain's own, a malformed value of a key the core reads refuses. Uninstall (ending
the setup) removes its declarations; undoing the end brings them back. An account.right whose account.new key is not landed is
recorded and goes with its setup (brain-api writes nothing for it: core/api/connections_test.py). Acts run as core_app with
core.caller set; the stand superuser only reads."""
import json, os
import psycopg
from lib import *
import lib; lib.ELEVATE = True   # these members act stepped up (core.elevated naming them); access/operator_role holds the side not stepped up

J = json.dumps
su, app = fresh_db("core_declarations"); w = World("core_declarations", su, app); C = Checks()
OP = w.person(9801, J({"kind": "Person", "name": "operator"}))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))          # first-operator.sql's "all": the operator its creator
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(9802, J({"kind": "Person", "name": "ana"}))
LAND = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"


def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def decl(k, v): return {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": v}
FILED = ("GlobalDeclaration", "LinkKind", "LinkKinds")
def setup(who, name, version, *bodies, holds=None):
    """a Setup holding the nodes it makes (its body's `holds`), and its declarations and link names filed `in` it; -> (setup id,
    [held ids]). holds: extra ids it holds"""
    ids, later = [], []
    for b in bodies:
        if callable(b) or b.get("kind") in FILED: later.append(b); continue
        ids.append(mk(who, b))
    s = mk(who, {"kind": "Setup", "name": name, "version": version, "holds": ids + list(holds or [])})
    for b in later:
        w.link(who, mk(who, b(ids) if callable(b) else b), s, IN)
    return s, ids
def land(who, s, scope=ALL): return w.act(who, LAND, (scope, s))
def declared(): return {k: (s, n, v) for k, s, n, v in w.run(A, "SELECT key, setup::text, name, value FROM core_declarations()")}
def code(who, s, scope=ALL):
    try: w.run(who, LAND, (scope, s)); return "done"
    except psycopg.Error as e: return e.sqlstate + " " + str(e).split("\n")[0]


C.add("0 an empty brain declares nothing: core_declarations() answers no row", declared() == {})

# ---- 1: a setup's declarations land with it -----------------------------------------------------------------------------------
PAGE = {"kind": "Page", "name": "frame"}
S1, (P1, GA, P1b) = setup(OP, "Web", 1, PAGE, {"kind": "Group", "name": "Account readers"}, {"kind": "Page", "name": "file"})
for d in (decl("web.page_frame", P1), decl("web.path:/x", P1), decl("web.shell", {"/panel": P1b}), decl("sensor:calendar", True),
          decl("web.route:GET /api/v", {"answer": {"status": 200, "body": {"v": 1}}}),
          decl("account.new:profile", {"body": {"kind": "Profile"}, "rights": [{"group": GA, "kind": "see"}]}),
          decl("D-depth", "1")):                                     # not a key the core reads: left where it is
    w.link(OP, mk(OP, d), S1, IN)
r = land(OP, S1)
D = declared()
C.add("1 the operator lands Web v1 on \"all\"", r == "done", r)
C.add("1 core_declarations() answers its six keys, each with the setup, its name and the value as written",
      sorted(D) == ["account.new:profile", "sensor:calendar", "web.page_frame", "web.path:/x", "web.route:GET /api/v", "web.shell"]
      and all(v[0] == S1 and v[1] == "Web" for v in D.values()) and D["web.page_frame"][2] == P1 and D["web.shell"][2] == {"/panel": P1b}, D)
C.add("1 a key the core does not read (D-depth) is not copied; a D-depth landed on \"all\" sets in_depth (here 1)",
      "D-depth" not in D and w.one("SELECT val FROM core_setting WHERE key = 'in_depth'") == 1)
C.add("1 the lander is recorded", w.one("SELECT count(*) FROM landed_decl WHERE by = %s", (OP,)) == 6)

# ---- 2: foreign ids ------------------------------------------------------------------------------------------------------------
SB, _ = setup(OP, "Other", 1, lambda ids: decl("web.path:/y", P1))
C.add("2 a declaration naming a node its setup does not carry refuses the landing (23514)", code(OP, SB).startswith("23514"), code(OP, SB))
SB2, (PB,) = setup(OP, "Other", 1, {"kind": "Group", "name": "g"}, decl("account.new:card", {"body": {"kind": "Card"}, "rights": [{"group": GA, "kind": "change"}]}))
C.add("2 ...a right for a group another setup carries refuses too (own groups only)", code(OP, SB2).startswith("23514"), code(OP, SB2))
SB3, _ = setup(OP, "Other", 1, decl("account.first_grant", {"connection": "c", "automation": P1, "days": 30, "writers": P1}))
C.add("2 ...and an automation or writers id it does not carry", code(OP, SB3).startswith("23514"), code(OP, SB3))
C.add("2 nothing of a refused landing stays: no landed row, no declaration", w.one("SELECT count(*) FROM landed WHERE name = 'Other'") == 0
      and all(v[1] == "Web" for v in declared().values()))

# ---- 3: duplicate keys --------------------------------------------------------------------------------------------------------
SD, (PD, *_) = setup(OP, "Dup", 1, PAGE, lambda ids: decl("web.path:/x", ids[0]))
C.add("3 another setup declaring a landed key refuses the landing (one setup a key)", code(OP, SD).startswith("23514") and "one setup a key" in code(OP, SD), code(OP, SD))
C.add("3 the key keeps its first setup's value", declared()["web.path:/x"][2] == P1)
SD2, _ = setup(OP, "Dup", 1, PAGE, lambda ids: decl("web.path:/z", ids[0]), lambda ids: decl("web.path:/z", ids[0]))
C.add("3 one setup declaring a key twice is refused", code(OP, SD2).startswith("23514"), code(OP, SD2))

# ---- 4: a newer version replaces its own keys and drops the removed ones --------------------------------------------------------
S2, (P2, *_) = setup(OP, "Web", 2, PAGE, lambda ids: decl("web.path:/x", ids[0]), lambda ids: decl("web.page_frame", ids[0]))
r = land(OP, S2); D = declared()
C.add("4 Web v2 lands", r == "done", r)
C.add("4 its keys now point at v2's nodes; v1's dropped keys are gone",
      sorted(D) == ["web.page_frame", "web.path:/x"] and D["web.path:/x"] == (S2, "Web", P2), D)
C.add("4 an older version is refused (forward only)", code(OP, S1).startswith("23514"))

# ---- 5: hosts and malformed values --------------------------------------------------------------------------------------------
# hosts are package declarations: web.host:<hostname> = {paths: {path: node id}}
C.add("5 own_hosts starts empty (code, no row); the operator names the brain's own hosts", w.one("SELECT fallback FROM core_settings() WHERE key = 'own_hosts'") == []
      and w.one("SELECT count(*) FROM core_setting WHERE key = 'own_hosts'") == 0
      and w.act(OP, "SELECT core_setting_set('own_hosts', %s)", (J(["brain.example.com", "panel.example.com"]),)) == "seen")
SH, (PH,) = setup(OP, "Site", 1, PAGE, lambda ids: decl("web.host:docs.example.com", {"paths": {"/": ids[0], "/a": ids[0]}}))
C.add("5 a setup declares a host with the ids it holds", land(OP, SH) == "done"
      and declared()["web.host:docs.example.com"] == (SH, "Site", {"paths": {"/": PH, "/a": PH}}), declared().get("web.host:docs.example.com"))
SH2, _ = setup(OP, "Site2", 1, PAGE, lambda ids: decl("web.host:docs.example.com", {"paths": {"/": ids[0]}}))
C.add("5 a second setup declaring the same host is refused (one setup a key)", code(OP, SH2).startswith("23514") and "one setup a key" in code(OP, SH2), code(OP, SH2))
SH3, _ = setup(OP, "Site3", 1, PAGE, decl("web.host:other.example.com", {"paths": {"/": P1}}))
C.add("5 a host naming an id its setup does not hold is refused", code(OP, SH3).startswith("23514") and "does not hold" in code(OP, SH3), code(OP, SH3))
for hn in ("brain.example.com", "x.brain.example.com", "panel.example.com"):
    SH4, _ = setup(OP, "Own", 1, PAGE, lambda ids: decl("web.host:" + hn, {"paths": {"/": ids[0]}}))
    C.add("5 the brain's own serving host (%s, core setting own_hosts) is refused" % hn, code(OP, SH4).startswith("23514") and "own serving host" in code(OP, SH4), code(OP, SH4))
for hk, hv in (("web.host:Docs.example.com", {"paths": {}}), ("web.host:localhost", {"paths": {}}), ("web.host:" + "a" * 250 + ".com", {"paths": {}}),
               ("web.host:ok.example.com", {"paths": {"x": "y"}}), ("web.host:ok.example.com", {"owner": OP, "paths": {}})):
    SH5, _ = setup(OP, "BadHost", 1, decl(hk, hv))
    C.add("5 %s = %s is refused (lowercase DNS of at most 253, {paths: {/path: id}} only)" % (hk[:40], J(hv)[:40]), code(OP, SH5).startswith("23514"), code(OP, SH5))
SH6, _ = setup(OP, "OldHost", 1, PAGE, lambda ids: decl("web:host:example.com", {"owner": OP}))
C.add("5 an operator key web:host:* is not a key the core reads: the landing ignores it", code(OP, SH6) == "done"
      and "web:host:example.com" not in declared(), code(OP, SH6))
w.run(OP, "SELECT core_end(%s, 'person')", (SH6,))
for k, v in (("web.shell", ["x"]), ("web.route:GET /api/s", {"setting": "version_badge"}), ("web.route:GET /api/s", {"script": "x"}),
             ("sensor:x", "yes"), ("account.right:profile:" + OP, {"kind": "own"}), ("web.pathx", "y")):
    SM, _ = setup(OP, "Bad", 1, decl(k, v))
    C.add("5 %s = %s is refused" % (k, J(v)), code(OP, SM).startswith("23514"), code(OP, SM))

# ---- 6: account.right ---------------------------------------------------------------------------------------------------------
SR, (GR, *_) = setup(OP, "Readers", 1, {"kind": "Group", "name": "readers"},
                  lambda ids: decl("account.right:profile:" + ids[0], {"kind": "change"}),
                  lambda ids: decl("account.right:missing:" + ids[0], {"kind": "see"}))
r = land(OP, SR); D = declared()
C.add("6 a setup granting its own group a right on another setup's account.new key lands", r == "done", r)
C.add("6 ...and a right on a key nobody declared is recorded with its granting setup (brain-api writes nothing for it)",
      D.get("account.right:missing:" + GR, (None,))[0] == SR and D.get("account.right:profile:" + GR, (None,))[0] == SR
      and "account.new:missing" not in D, D)
SR2, _ = setup(OP, "Readers2", 1, decl("account.right:profile:" + GA, {"kind": "see"}))
C.add("6 a right for a group the setup does not carry is refused", code(OP, SR2).startswith("23514"), code(OP, SR2))

# ---- 7: uninstall -------------------------------------------------------------------------------------------------------------
w.run(OP, "SELECT core_end(%s, 'person')", (SR,))
D = declared()
C.add("7 ending a setup (uninstall) removes its declarations, its rights included", not any(v[0] == SR for v in D.values())
      and w.one("SELECT count(*) FROM landed_decl WHERE setup = %s", (SR,)) == 0, D)
w.run(OP, "SELECT core_unend(%s, 'person')", (SR,))
C.add("7 undoing the end copies them again while \"all\"'s landing names that setup", sum(1 for v in declared().values() if v[0] == SR) == 2)
w.run(OP, "SELECT core_end(%s, 'person')", (S2,))
C.add("7 another setup may take a key an uninstalled one held", "web.path:/x" not in declared() and land(OP, SD) == "done"
      and declared()["web.path:/x"][1] == "Dup")

# ---- 8: only "all" -------------------------------------------------------------------------------------------------------------
G = mk(A, {"kind": "Group", "name": "ana's"})
SG, _ = setup(A, "Mine", 1, PAGE, lambda ids: decl("web.path:/mine", ids[0]))
C.add("8 a setup landed on a group (not \"all\") lands and copies nothing", land(A, SG, G) == "done" and "web.path:/mine" not in declared())
C.add("8 ana (no change on \"all\") may not land on \"all\"", code(A, SG).startswith("42501"), code(A, SG))

# ---- 9: walls and grants -------------------------------------------------------------------------------------------------------
rd = w.act(OP, "SELECT 1 FROM landed_decl")
C.add("9 core_app reads no row of landed_decl directly (no grant; walls on, no policy)", rd == "nothing" or rd.startswith("refused"), rd)
C.add("9 PUBLIC may execute none of b2_decl_*, b2_land_decls, core_declarations(); core_app may execute core_declarations()",
      not any(w.one("SELECT has_function_privilege('public', %s, 'EXECUTE')", (f,))
              for f in ("b2_decl_key(text)", "b2_decl_bad(text,jsonb)", "b2_decl_ids(text,jsonb)", "b2_land_decls(uuid,uuid,text)",
                        "core_declarations()"))
      and w.one("SELECT has_function_privilege('core_app', 'core_declarations()', 'EXECUTE')"))

# ---- 14: holds ------------------------------------------------------------------------------------------------------------------
P14 = mk(OP, {"kind": "Page", "name": "p14"})
SA, _ = setup(OP, "HoldA", 1, holds=[P14])
C.add("14 a setup holding an id lands; the hold is recorded", land(OP, SA) == "done" and w.one("SELECT name FROM landed_hold WHERE id = %s", (P14,)) == "HoldA")
SB_, _ = setup(OP, "HoldB", 1, decl("web.path:/p14", P14), holds=[P14])
C.add("14 another setup holding the same id is refused (one setup an id)", code(OP, SB_).startswith("23514") and "one setup an id" in code(OP, SB_), code(OP, SB_))
OA = mk(A, {"kind": "Page", "name": "ana's"})
SC_, _ = setup(OP, "HoldC", 1, holds=[OA])
C.add("14 holding a node the lander may not change is refused", code(OP, SC_).startswith("42501"), code(OP, SC_))
GADM = mk(OP, {"kind": "Group", "name": "admins"}); w.link(OP, GADM, ALL, CHANGE)
for what, hid in (("'all'", ALL), ("the owner", OP), ("a person's sign-in identity", A), ("a group that administers 'all'", GADM)):
    S5, _ = setup(OP, "Hold5", 1, holds=[hid])
    C.add("14 holding %s is refused" % what, code(OP, S5).startswith("23514"), code(OP, S5))
P14b = mk(OP, {"kind": "Page", "name": "p14b"})
SA2, _ = setup(OP, "HoldA", 2, decl("web.path:/p14b", P14b), holds=[P14b])
C.add("14 a newer version that no longer holds an id releases it", land(OP, SA2) == "done"
      and w.one("SELECT count(*) FROM landed_hold WHERE id = %s", (P14,)) == 0 and w.one("SELECT name FROM landed_hold WHERE id = %s", (P14b,)) == "HoldA")
C.add("14 ...so another setup may hold it now", land(OP, SB_) == "done" and declared()["web.path:/p14"][1] == "HoldB")
SA3, _ = setup(OP, "HoldA", 3)
C.add("14 dropping an id takes the declarations that named it", land(OP, SA3) == "done" and "web.path:/p14b" not in declared())
w.run(OP, "SELECT core_end(%s, 'person')", (SB_,))
C.add("14 uninstalling releases everything it held", w.one("SELECT count(*) FROM landed_hold WHERE setup = %s", (SB_,)) == 0
      and "web.path:/p14" not in declared())

# ---- 11: collection depth is set only by a D-depth landed on "all" --------------------------------------------
SBASE, _ = setup(OP, "Base", 1, {"kind": "LinkKind", "code": 103, "name": "about"},
                     {"kind": "LinkKinds", "names": {"102": "works_at", "110": "lands", "7": "keeps"}})
r = land(OP, SBASE)
C.add("11 Base lands; in_depth is what the D-depth landed in 1 set, 1", r == "done" and w.one("SELECT val FROM core_setting WHERE key = 'in_depth'") == 1, r)
X1, X2, X3 = mk(OP, {"kind": "Collection", "name": "x1"}), mk(OP, {"kind": "Collection", "name": "x2"}), mk(OP, {"kind": "Card", "title": "c"})
w.link(OP, X3, X1, IN)
C.add("11 depth 1 holds: an item in a collection in a collection is refused", w.act(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (X1, X2)).startswith("refused"))
SB0, _ = setup(OP, "Bad", 1, decl("core.depth", 3))
C.add("11 a setup that declares core.depth is refused: not a key the core reads", code(OP, SB0).startswith("23514")
      and w.one("SELECT val FROM core_setting WHERE key = 'in_depth'") == 1)
C.add("11 in_depth is not a core setting (core_setting_set refuses it, and depth stays as it was)",
      w.act(OP, "SELECT core_setting_set('in_depth', '2')").startswith("refused") and w.one("SELECT val FROM core_setting WHERE key = 'in_depth'") == 1)
# ---- 12: link names from the LinkKind records a landed setup carries --------------------------------------------------------------
LN = dict(w.run(A, "SELECT code, name FROM core_link_names()"))
C.add("12 core_link_names() answers Base's LinkKind and LinkKinds records, never 110 or a core kind", LN == {102: "works_at", 103: "about"}, LN)
w.run(OP, "SELECT core_end(%s, 'person')", (SBASE,))
C.add("12 uninstalling Base takes its names; the depth is the core's and stays",
      w.run(A, "SELECT count(*) FROM core_link_names()")[0][0] == 0 and w.one("SELECT val FROM core_setting WHERE key = 'in_depth'") == 1)
# ---- 13: core settings worker_on and broker_identity ------------------------------------------------------------------------------
C.add("13 defaults (code, no row): worker_on true, broker_identity null; anyone reads them",
      dict(w.run(A, "SELECT key, coalesce(value, fallback) FROM core_settings() WHERE key IN ('worker_on', 'broker_identity')")) == {"worker_on": True, "broker_identity": None}
      and w.one("SELECT count(*) FROM core_setting WHERE key IN ('worker_on', 'broker_identity')") == 0)
C.add("13 ana may not change a core setting", w.act(A, "SELECT core_setting_set('worker_on', 'true')").startswith("refused"))
C.add("13 the operator turns the worker on", w.act(OP, "SELECT core_setting_set('worker_on', 'true')") == "seen"
      and w.one("SELECT value FROM core_setting WHERE key = 'worker_on'") is True)
C.add("13 the broker is never the operator", w.act(OP, "SELECT core_setting_set('broker_identity', %s)", (J(OP),)).startswith("refused"))
C.add("13 the operator names the broker", w.act(OP, "SELECT core_setting_set('broker_identity', %s)", (J(A),)) == "seen"
      and w.one("SELECT value FROM core_setting WHERE key = 'broker_identity'") == A)
BM = w.person(9803, J({"kind": "Person", "name": "broker member"}))
OPG = w.run(OP, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "Operator"}),))[0][0]
w.act(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (OP, OPG))          # bootstrap's first member
import datetime
w.act(BM, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (BM, J({"consent": "member", "group": OPG,
      "until": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()})))
w.act(OP, "SELECT core_member_add(%s, %s)", (BM, OPG))          # a member adds a person who consented (members are equal)
ADG = mk(OP, {"kind": "Group", "name": "admins of all"}); w.act(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (ADG, ALL))
BM2 = w.person(9804, J({"kind": "Person", "name": "admin member"}))
w.act(BM2, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (BM2, J({"consent": "member", "group": ADG,
      "until": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()})))
BM2_IN = w.act(OP, "SELECT core_member_add(%s, %s)", (BM2, ADG))          # a person joins a group only with their consent
C.add("13 the broker is never a member of the operator's group, nor of a group that administers \"all\" (as connections.broker_ok)",
      BM2_IN == "seen" and w.act(OP, "SELECT core_setting_set('broker_identity', %s)", (J(BM),)).startswith("refused")
      and w.act(OP, "SELECT core_setting_set('broker_identity', %s)", (J(BM2),)).startswith("refused")
      and w.one("SELECT value FROM core_setting WHERE key = 'broker_identity'") == A
      and w.run(A, "SELECT core_broker_ok(%s::uuid), core_broker_ok(%s::uuid), core_broker_ok(%s::uuid), core_broker_ok(%s::uuid)", (BM, OP, A, OPG))[0] == (False, False, True, False))
C.add("13 a member of the operator's group changes a core setting; the setting is then the group's, not one id's",
      w.act(BM, "SELECT core_setting_set('worker_on', 'false')") == "seen" and w.act(BM, "SELECT core_setting_set('worker_on', 'true')") == "seen")
S13, _ = setup(OP, "HoldOp", 1, holds=[OPG])
C.add("13 no setup holds the operator's group", code(OP, S13).startswith("23514"), code(OP, S13))
S13b, _ = setup(OP, "HoldOp", 1, holds=[BM])
C.add("13 ...nor a member of it", code(OP, S13b).startswith("23514"), code(OP, S13b))
C.add("13 own_hosts: the operator sets the brain's own hosts (a list of host names), nothing else",
      w.act(OP, "SELECT core_setting_set('own_hosts', %s)", (J(["brain.example.com", "panel.example.com", "api.example.org"]),)) == "seen"
      and w.act(OP, "SELECT core_setting_set('own_hosts', '\"x\"')").startswith("refused")
      and w.act(A, "SELECT core_setting_set('own_hosts', '[]')").startswith("refused"))
C.add("13 no other key, no other shape", w.act(OP, "SELECT core_setting_set('version_badge', '3')").startswith("refused")
      and w.act(OP, "SELECT core_setting_set('worker_on', '1')").startswith("refused"))
# the policy limits are the operator:limits record (limits.py), not a core setting
C.add("13 a limit is not a core setting (core_setting_set refuses limit:<name> and ceiling:<name>)",
      w.act(OP, "SELECT core_setting_set('limit:grant_days', '30')").startswith("refused")
      and w.act(OP, "SELECT core_setting_set('ceiling:fanout_nodes', '30')").startswith("refused")
      and w.one("SELECT count(*) FROM core_setting WHERE key LIKE 'limit:%%' OR key LIKE 'ceiling:%%'") == 0)

# ---- 10: core_account_rights takes a group's id (a declaration names groups by id) -----------------------------------------------
P = w.person(9805, J({"kind": "Person"}))
AG = w.run(P, "SELECT core_key_id('account-group:' || %s)::text", (P,))[0][0]
w.run(P, "SELECT core_node_key('account-group:' || %s, %s)", (P, J({"kind": "Group", "name": "Account"})))
w.link(P, P, AG, MEMBER)
GB = w.run(OP, "SELECT id::text FROM core_node_key('group:first', %s)", (J({"kind": "Group", "name": "first"}),))[0][0]
with As(w.app, P) as x:                                          # as sign-in: the node and its rights in one transaction
    NP = x.execute("SELECT id::text FROM core_node_space_key(%s, 'profile', %s)", (AG, J({"kind": "Profile"}))).fetchone()[0]
    x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (GB, NP))
added = w.run(OP, "SELECT core_account_rights(%s, %s::jsonb)", (P, J([{"key": "profile", "rights": [{"group": GR, "kind": "change"}]}])))[0][0]
C.add("10 core_account_rights writes a right for a group named by its id", added == 1
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (GR, NP)) == 1, added)

su.close(); app.close()
finish("declarations", C, "declarations: a setup landed on \"all\" declares what the core serves, its hosts included; one setup a key, held ids only, never the brain's own host; uninstall removes them",
       {}, "core/sql; acts run as core_app, the stand superuser only reads")

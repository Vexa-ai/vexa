"""tool removal (core/sql/61-tool-removal.sql, schema step 51): a declared tool can be taken off the tool list.
What brain-api offers (mcp.declared) is read the way it reads it: core_declared's kept rows (landed_seq, or the operator's parent) and
core_landed_tools. A tool goes when it is ended, when its Setup is ended, when a newer version of its Setup lands without it (on the
caller, or on a group the caller is in), and, for a Setup the operator wrote, when a landing on the caller's side supersedes it: a
landing the operator made, or of a newer Setup the operator wrote (a group creator's own same-name Setup never does).
Each such act moves core_tools_moved, so a live session hears notifications/tools/list_changed. What stays: a landing still current
on its own scope, and an operator's Setup that a landing under another name does not touch."""
import ast, json, os, sys, time
from lib import *

MCP = {n.targets[0].id: n.value.value for n in ast.parse(open(os.path.join(REPO, "core", "api", "mcp.py")).read()).body
       if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
       and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
J = json.dumps
su, app = fresh_db("core_tool_removal"); w = World("core_tool_removal", su, app); C = Checks()
OP = w.person(9901, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A, B = w.person(9902, "ana"), w.person(9903, "ben")
SH = "00000000-0000-0000-0000-0000000000ff"


def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def end(n, who): return w.run(who, "SELECT core_end(%s, 'person')", (n,))[0][0]
def unend(n, who): return w.run(who, "SELECT core_unend(%s, 'person')", (n,))[0][0]
def setup(who, name, version, *tools):
    s = mk(who, {"kind": "Setup", "name": name, "version": version})
    ids = {}
    for t in tools:
        ids[t] = mk(who, {"kind": "Tool", "name": t, "calls": []}); w.link(who, ids[t], s, IN)
    return s, ids


def offered(who):
    """mcp.declared's rows: core_declared kept (landed_seq or sv) plus core_landed_tools"""
    kept = {json.loads(r[1])["name"] for r in w.run(who, MCP["DECLARED_CALL"], {"sh": SH}) if r[6] is not None or r[7]}
    return kept | {json.loads(r[0])["name"] for r in w.run(who, "SELECT body FROM core_landed_tools()")}


def offered_rows(who):
    """(tool id, name, tv, landing seq) of every row mcp.declared keeps"""
    rows = [(str(r[0]), json.loads(r[1])["name"], r[5], r[6]) for r in w.run(who, MCP["DECLARED_CALL"], {"sh": SH}) if r[6] is not None or r[7]]
    seen = {r[0] for r in rows}
    return rows + [(str(t), json.loads(b)["name"], tv, l) for t, b, tv, l in w.run(who, "SELECT tid, body, tv, landed_seq FROM core_landed_tools()")
                   if str(t) not in seen]


def winner(who):
    """name -> tool id that answers it, in mcp.declared's order: the operator's tools (tv) first, then landing seq, then id"""
    rows = offered_rows(who)
    out = {}
    for tid, name, tv, l in sorted(rows, key=lambda r: (0 if r[2] else 1, r[3] if r[3] is not None else 0, r[0])):
        out.setdefault(name, tid)
    return out


def hi(): return w.run(None, "SELECT hi::text FROM core_stream_changes(NULL, 1)")[0][0]
def window(act):
    """run act(); -> (its result, core_tools_moved over exactly its window)"""
    time.sleep(0.05); lo = hi(); r = act(); time.sleep(0.05); h = hi()
    return r, w.run(None, "SELECT core_tools_moved(%s::numeric, %s::numeric)", (lo, h))[0][0]


# 1. Ana's own Setup v1 with two tools, landed on herself
S1, T = setup(A, "probe", 1, "dyn_probe", "dyn_keep")
w.link(A, A, S1, 110)
C.add("1 landed: both tools offered", {"dyn_probe", "dyn_keep"} <= offered(A), sorted(offered(A)))

# 2. an ended Tool drops out; its end moves the tool counter; an undo brings it back and moves it again
r, moved = window(lambda: end(T["dyn_probe"], A))
C.add("2 the Tool is ended", r is not None, r)
C.add("2 an ended Tool is not offered; the other tool of its Setup is", "dyn_probe" not in offered(A) and "dyn_keep" in offered(A), sorted(offered(A)))
C.add("2 core_tools_moved: yes over the end's window (node.end of a Tool)", moved is True, moved)
r, moved = window(lambda: unend(T["dyn_probe"], A))
C.add("2 undone: offered again, and the undo moved the counter", "dyn_probe" in offered(A) and moved is True, (sorted(offered(A)), moved))

# 3. Setup v2 under the same name without dyn_probe, landed on the same scope: v1's tools go, v2's come
S2, T2 = setup(A, "probe", 2, "dyn_keep2")
r, moved = window(lambda: w.link(A, A, S2, 110))
got = offered(A)
C.add("3 Setup v2 landed without the tool: v1's tools are not offered (dyn_probe, dyn_keep), v2's is (dyn_keep2)",
      "dyn_probe" not in got and "dyn_keep" not in got and "dyn_keep2" in got, sorted(got))
C.add("3 core_tools_moved: yes over the newer landing's window", moved is True, moved)
C.add("3 the v1 lands link is still there (never taken back): history stays",
      w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 110", (A, S1)) == 1)

# 4. an ended Setup takes all its tools; the end moves the counter
r, moved = window(lambda: end(S2, A))
C.add("4 an ended Setup offers none of its tools", "dyn_keep2" not in offered(A), sorted(offered(A)))
C.add("4 core_tools_moved: yes over the Setup's end", moved is True, moved)

# 5. a group's landing (core_landed_tools, R2's group offering): v1 on G, then v2 on G without the tool
G = mk(A, {"kind": "Group", "name": "team"}); w.join(A, B, G)
SG1, TG = setup(A, "team tools", 1, "team_old", "team_both")
w.link(A, G, SG1, 110)
C.add("5 landed on Ben's group: Ben is offered its tools", {"team_old", "team_both"} <= offered(B), sorted(offered(B)))
SG2, TG2 = setup(A, "team tools", 2, "team_new"); w.link(A, TG["team_both"], SG2, IN)
w.link(A, G, SG2, 110)
got = offered(B)
C.add("5 v2 landed on the group without team_old: Ben is offered team_new and team_both, not team_old",
      "team_old" not in got and {"team_new", "team_both"} <= got, sorted(got))
lt = {json.loads(r[0])["name"]: str(r[1]) for r in w.run(B, "SELECT body, sid FROM core_landed_tools()")}
C.add("5 core_landed_tools offers team_both from v2 only", lt.get("team_both") == SG2 and "team_old" not in lt, lt)
end(TG["team_both"], A)
C.add("5 core_landed_tools: an ended Tool is not offered", "team_both" not in offered(B), sorted(offered(B)))

# 6. a landing is current per scope: v1 landed on Ben himself stays while v2 is current on the group
SB1, TB = setup(A, "per scope", 1, "scope_v1"); w.link(A, B, SB1, SEE); w.link(A, B, TB["scope_v1"], SEE)
w.link(B, B, SB1, 110)
SB2, _ = setup(A, "per scope", 2, "scope_v2"); w.link(A, G, SB2, 110)
got = offered(B)
C.add("6 v1 current on Ben's own scope and v2 on his group: both versions' tools are offered", {"scope_v1", "scope_v2"} <= got, sorted(got))

# 7. the operator's own Setup: written and landed by the operator, then v2 without the tool
SO1, TO = setup(OP, "Dynamic MCP probe", 1, "op_probe", "op_keep"); w.link(OP, OP, SO1, 110)
C.add("7 the operator's v1: its tools offered", {"op_probe", "op_keep"} <= offered(OP), sorted(offered(OP)))
SO2, _ = setup(OP, "Dynamic MCP probe", 2, "op_new")
r, moved = window(lambda: w.link(OP, OP, SO2, 110))
got = offered(OP)
C.add("7 the operator's v2 landed: v1's tools gone though the operator wrote v1 (superseded), v2's offered",
      "op_probe" not in got and "op_keep" not in got and "op_new" in got and moved is True, (sorted(got), moved))
r, moved = window(lambda: end(SO2, OP))
C.add("7 v2 ended: none of either version offered (v1 is still superseded by the landing record)",
      not ({"op_probe", "op_keep", "op_new"} & offered(OP)) and moved is True, (sorted(offered(OP)), moved))

# 8. an operator seed Setup offered to a reader by sv alone (not landed). Only the operator's side may supersede it: a landing the operator
#    made, or a newer Setup the operator wrote. A group creator who is not the operator lands a same-name, newer Setup on the group (hostile):
#    the operator's tools stay, and the operator's tool still answers the name (mcp.declared's order). An ended seed Tool goes.
SEED, TS = setup(OP, "Starter", 1, "seed_a", "seed_b")
for n in (SEED, TS["seed_a"], TS["seed_b"]): w.link(OP, B, n, SEE)
C.add("8 the operator's Setup, seen and not landed: Ben is offered its tools", {"seed_a", "seed_b"} <= offered(B), sorted(offered(B)))
end(TS["seed_b"], OP)
C.add("8 an ended operator Tool is not offered", "seed_b" not in offered(B) and "seed_a" in offered(B), sorted(offered(B)))
OTHER, _ = setup(A, "Not Starter", 5, "other_t"); w.link(A, G, OTHER, 110)
C.add("8 a landing under another name on Ben's group leaves the seed offered", "seed_a" in offered(B), sorted(offered(B)))
SEED2, TA = setup(A, "Starter", 2, "seed_a", "seed_new"); w.link(A, G, SEED2, 110)
got, win, ids = offered(B), winner(B), {r[0] for r in offered_rows(B)}
C.add("8 hostile: Ana (group creator, not the operator) lands Starter v2 on Ben's group: the operator's Starter v1 stays for Ben",
      TS["seed_a"] in ids and "seed_new" in got, (TS["seed_a"], sorted(got)))
C.add("8 hostile: the operator's seed_a still answers the name, not Ana's same-named tool",
      win.get("seed_a") == TS["seed_a"] and win.get("seed_a") != TA["seed_a"], (win.get("seed_a"), TS["seed_a"], TA["seed_a"]))
SEED3, T3 = setup(OP, "Starter", 3, "seed_v3")
for n in (SEED3, T3["seed_v3"]): w.link(OP, A, n, SEE)
w.link(A, G, SEED3, 110)
got = offered(B)
C.add("8 a newer Starter the operator wrote, landed on Ben's group: the operator's Starter v1 is superseded for Ben",
      "seed_a" not in got and "seed_v3" in got, sorted(got))
C.add("8 ...for Ben only: the operator, whose side has no Starter landing, is still offered seed_a",
      "seed_a" in offered(OP), sorted(offered(OP)))

# 9. like_open as brain-api checks it (core/api/toolsession.refuse_unlike_open, its real SQL, as core_app): plain reads, no lock. A caller
#    who may only read the named node takes no lock on it, so its owner's edit never waits; and a kind edit committed before the check
#    run after the batch's steps refuses it, and nothing of the batch survives (mcp.run_writes' last check, in the batch's transaction)
sys.path.insert(0, os.path.join(REPO, "core", "api"))
import uuid, toolsession


class Refused(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.msg, s.extra = status, msg, extra


class Server:
    Fail = Refused
    @staticmethod
    def U(v, what="id"):
        try: return str(uuid.UUID(str(v)))
        except ValueError: raise Refused(400, "%s is not a uuid" % what)


toolsession.server = Server
OFFER = toolsession.offer_of({"on": "Setup", "like_open": ["other"]})
OPEN = toolsession.OpenNode(id=SEED, rev=1, kind="Setup", body={}, facts={}, caller_can_change=False)
X = mk(OP, {"kind": "Setup", "name": "named", "version": 1}); w.link(OP, B, X, SEE)
C.add("9 Ben may read the named node and not change it",
      w.run(B, "SELECT core_may_see(%s), core_may_change(%s)", (X, X))[0] == (True, False))


def owner_edit(kind, rev):
    """the operator (X's owner) sets X's kind, waiting at most 300 ms for a lock -> 'done' | 'waited'"""
    try:
        with As(c2, OP) as y:
            y.execute("SET LOCAL lock_timeout = '300ms'")
            y.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (J({"kind": kind, "name": "named", "version": 1}), rev + 1, X))
        return "done"
    except psycopg.errors.LockNotAvailable:
        return "waited"


def marks(m): return w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'mark' = %s", (B, m))


c1, c2 = app_conn(w.db), app_conn(w.db)
with As(c1, B) as x:                                   # Ben's like_open call: the first check, his step, the check after the steps
    toolsession.refuse_unlike_open(x, "like_setup", OFFER, OPEN, {"other": X})
    x.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s::jsonb, 'person')", (B, J({"kind": "mark", "mark": "kept"})))
    toolsession.refuse_unlike_open(x, "like_setup", OFFER, OPEN, {"other": X})
    edit = owner_edit("Setup", w.one("SELECT rev FROM node WHERE id = %s", (X,)))   # while Ben's transaction is still open
C.add("9 hostile: Ben's like_open checks took no lock on the operator's node: its edit went through at once, Ben's call still open",
      edit == "done", edit)
C.add("9 a call whose named node stays of the open node's kind commits its step", marks("kept") == 1, marks("kept"))
refusal = None
try:
    with As(c1, B) as x:
        toolsession.refuse_unlike_open(x, "like_setup", OFFER, OPEN, {"other": X})            # passes: X is a Setup
        x.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s::jsonb, 'person')", (B, J({"kind": "mark", "mark": "gone"})))
        edit = owner_edit("Item", w.one("SELECT rev FROM node WHERE id = %s", (X,)))       # the kind edit commits meanwhile
        toolsession.refuse_unlike_open(x, "like_setup", OFFER, OPEN, {"other": X})            # the check after the steps
except Refused as e:
    refusal = e
C.add("9 a kind edit committed before the check after the steps: 400 like_open, naming the input",
      edit == "done" and refusal is not None and refusal.status == 400 and "of kind Item" in refusal.msg
      and refusal.extra.get("reason") == "like_open", (edit, refusal and (refusal.status, refusal.msg)))
C.add("9 ...and nothing of that batch survives (its step rolled back)", marks("gone") == 0, marks("gone"))
c1.close(); c2.close()

C.add("PUBLIC may not execute core_declared, core_landed_tools, core_tools_moved",
      not any(w.one("SELECT has_function_privilege('public', %s, 'EXECUTE')", (f,))
              for f in ("core_declared(uuid)", "core_landed_tools()", "core_tools_moved(numeric,numeric)")))
su.close(); app.close()
finish("72_tool_removal", C, "tool removal: an ended Tool or Setup, a newer landed version and a superseded operator Setup take tools off the list, and each moves the tool counter",
       {}, "core/sql at step 51; acts run as core_app, the stand superuser only reads")

"""Which landed tools count as the operator's (core/sql/68-group-tools.sql, schema step 58): core_landed_tools's `tv` is "a member of
the operator's group wrote this revision", as core_declared's. Acts run as core_app with core.caller set, inspections as the superuser.
  1 an ordinary caller is offered a tool the operator landed on "all", and it counts as the operator's; core_declared alone gives
    that caller no landing (it may not see "all"), which is why this function decides;
  2 a tool an ordinary person, or an agent's own identity, wrote never counts, wherever it landed and whoever asks: nor by step 16's
    hand-set mark, nor under the same name, nor written by a holder of change on the operator's group who is no member;
  3 a tool of the operator's that someone else edits stops counting at that edit, and counts again when the operator writes it again;
  4 a writer who leaves the operator's group takes the standing of the tools they wrote along;
  5 under an automation's cause no tool counts, whoever the caller is."""
import datetime, json
from lib import *
import lib; lib.ELEVATE = True   # step 72: these members act stepped up (core.elevated naming them); 96_operator_role holds the unmarked side

C = Checks(); J = json.dumps
DB = "core_group_tools"
su, app = fresh_db(DB); w = World(DB, su, app)
OP = bootstrap(DB, "owner@tools.example")
G = w.run(OP, "SELECT core_key_id('operator:group')::text")[0][0]
A, B, AGENT, H, M2 = (w.person(9810 + i, n) for i, n in enumerate(("ana", "ben", "agent", "holder", "second")))


def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0])
def edit(who, n, body): w.run(who, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(body), n))
def tool(name, **k): return {"kind": "Tool", "name": name, "calls": [], **k}
def setup(who, name, *tools, version=1):
    s = mk(who, {"kind": "Setup", "name": name, "version": version})
    ids = [mk(who, tool(t)) for t in tools]
    for t in ids: w.link(who, t, s, IN)
    return s, ids
def rows(who, cause=None):
    """tool id -> tv, as mcp.declared reads core_landed_tools"""
    with As(w.app, who) as c:
        if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J(cause),))
        return {str(r[0]): r[1] for r in c.execute("SELECT tid, tv FROM core_landed_tools()").fetchall()}
def declared(who):
    with As(w.app, who) as c:
        return {str(r[0]): (r[1], r[2]) for r in c.execute("SELECT tid, tv, landed_seq FROM core_declared(%s::uuid)",
                                                          ("00000000-0000-0000-0000-0000000000ff",)).fetchall()}


# 1
S, (T,) = setup(OP, "base", "do_it")
for n in (S, T): w.link(OP, ALL, n, SEE)
w.link(OP, ALL, S, 110)
C.add("1 core_declared gives an ordinary caller no landing of it (landed_seq null): «all» is not theirs to see", declared(A).get(T, (None, None))[1] is None, declared(A))
C.add("1 ana and ben are offered the operator's tool and it counts as the operator's", rows(A).get(T) is True and rows(B).get(T) is True, (rows(A), rows(B)))
C.add("1 so it is for the operator", rows(OP).get(T) is True, rows(OP))

# 2
SA, (TA,) = setup(A, "mine", "ana_tool"); w.link(A, A, SA, 110)
C.add("2 ana's own tool, landed on ana: offered, not the operator's", rows(A).get(TA) is False, rows(A))
TEAM = mk(A, {"kind": "Group", "name": "team"}); w.join(A, B, TEAM)
SG, (TG, TSAME) = setup(A, "team", "team_tool", "do_it"); w.link(A, TEAM, SG, 110)
C.add("2 ana's tools landed on ben's group, one under the operator's tool's name: offered to ben, neither the operator's",
      rows(B).get(TG) is False and rows(B).get(TSAME) is False and rows(B).get(T) is True, rows(B))
su.execute("INSERT INTO core_vouched (node, rev) SELECT id, rev FROM node WHERE id = %s", (TG,))
C.add("2 step 16's mark set by hand changes nothing (the mark is there, the tool does not count)",
      w.one("SELECT core_vouched_now(%s)", (TG,)) is True and rows(B).get(TG) is False, rows(B))
SX, (TX,) = setup(AGENT, "agents", "agent_tool"); w.link(AGENT, A, SX, SEE); w.link(AGENT, A, TX, SEE); w.link(A, A, SX, 110)
C.add("2 a tool an agent's own identity wrote: offered to ana, not the operator's", rows(A).get(TX) is False, rows(A))
w.link(OP, H, G, CHANGE)
SH, (TH,) = setup(H, "holders", "holder_tool"); w.link(H, H, SH, 110)
C.add("2 a holder of change on the operator's group who is no member: not the operator's", w.one("SELECT core_operator_member(%s)", (H,)) is False and rows(H).get(TH) is False, rows(H))

# 3
w.link(OP, A, T, CHANGE); edit(A, T, tool("do_it", note="ana was here"))
C.add("3 ana edits the operator's tool: no longer the operator's, for ana, ben and the operator", [rows(x).get(T) for x in (A, B, OP)] == [False] * 3, [rows(x).get(T) for x in (A, B, OP)])
edit(OP, T, tool("do_it"))
C.add("3 the operator writes it again: the operator's again", rows(B).get(T) is True, rows(B))

# 4
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=30)).isoformat()
w.must(M2, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (M2, J({"consent": "member", "group": G, "until": until})))
w.run(OP, "SELECT core_member_add(%s, %s)", (M2, G))
S2, (T2,) = setup(M2, "seconds", "second_tool")
for n in (S2, T2): w.link(M2, ALL, n, SEE)
w.link(M2, ALL, S2, 110)
C.add("4 a second member's tool is the operator's", rows(B).get(T2) is True, rows(B))
w.run(OP, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (M2, G))
C.add("4 removed from the group, what they wrote no longer counts", w.one("SELECT core_operator_member(%s)", (M2,)) is False and rows(B).get(T2) is False, rows(B))

# 5
for who, n in ((A, "ana"), (OP, "the operator")):
    r = rows(who, cause={"automation": T})
    C.add("5 under an automation's cause no tool counts as the operator's, asked as %s" % n, T in r and not any(r.values()), r)

# every row agrees with core_declared's rule and with core_operator_member of the writer
for who in (A, B, OP, H):
    r = rows(who)
    C.add("tv is core_operator_member(writer) on each row offered to %s" % who[:8],
          all(v is w.one("SELECT core_operator_member(by) FROM node WHERE id = %s", (t,)) for t, v in r.items()), r)
finish("81_group_tools", C, "a landed tool counts as the operator's exactly when a member of the operator's group wrote its current revision")

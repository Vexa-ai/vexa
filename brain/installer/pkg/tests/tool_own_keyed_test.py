"""A tool's keyed create in the caller's own space (pkg/tools.py): what it compiles to, what the compiler refuses, and, on the
fake brain, that a second call makes no second node.

    python3 installer/pkg/tests/tool_own_keyed_test.py
"""
import ast, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import where                                                 # noqa: E402,F401  (makes `import pkg` work)
from fake import FakeBrain, ToolRefused                      # noqa: E402
from pkg.install import resolve                              # noqa: E402
from pkg.load import Refused                                 # noqa: E402
from pkg.tools import read_tool, tool_node                    # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

SEED = "tool:meetings/allow_agent"


LINKS = {"Filed": ["in"], "About": 103}


def compiled(steps, extra=""):
    """one Tool class with these steps -> its Tool node body, as compiler.py makes it (seed key tool:meetings/allow_agent)"""
    src = 'class AllowAgent(Tool):\n    """Let the agent read my calls."""\n%s    steps = [%s]\n' % (extra, steps)
    tool = read_tool(ast.parse(src).body[0], "meetings.AllowAgent")
    return tool_node(tool, "meetings.AllowAgent", lambda n: n, LINKS.get, seed_key=SEED)


def refusal(steps, extra=""):
    try:
        compiled(steps, extra)
        return None
    except Refused as e:
        return str(e)


CREATE = 'do.create(as_="consent", own_key="agent-reads-my-calls", body={"kind": "AgentReadsMyCalls"})'

# ── compile output ───────────────────────────────────────────────────────────────────────────────────────────────────────
body = compiled(CREATE)
check("1 an own_key create compiles to a keyed node op with no space, its key the tool's own: tool:@seed{<the Tool's key>}:<word>",
      body["calls"] == [{"op": "node", "as": "consent", "body": {"kind": "AgentReadsMyCalls"},
                         "key": "tool:@seed{tool:meetings/allow_agent}:agent-reads-my-calls"}], body["calls"])
check("2 a create without own_key is as before: {op: node, as, body}",
      compiled('do.create(as_="n", body={"kind": "X"})')["calls"] == [{"op": "node", "as": "n", "body": {"kind": "X"}}])

# the install fills the Tool's id: the key then has the core's tool:<this Tool's id>: prefix (core/api/mcp.py step_limits R2/S8)
B = FakeBrain()
calls = json.loads(resolve(json.dumps(compiled(CREATE)["calls"]), B))
check("3 installed, the key is tool:<the Tool's id>:agent-reads-my-calls, the only key the core lets this tool make",
      calls[0]["key"] == "tool:%s:agent-reads-my-calls" % B.sid(SEED) and calls[0]["key"].startswith("tool:%s:" % B.sid(SEED)),
      calls[0]["key"])
check("4 @seed: as before is untouched by @seed{...}", resolve("@seed:x/y", B) == B.sid("x/y") and resolve("a@seed{x/y}:b", B) == "a%s:b" % B.sid("x/y"))

# ── refusals ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
why = refusal('do.create(as_="c", key="agent", body={"kind": "X"})')
check("5 a key= on a create (any space) is refused: the only key is own_key, in the caller's own space", why and "own space" in why, why)
why = refusal('do.create(as_="c", own_key="a", space="group:meetings", body={"kind": "X"})')
check("6 a space the package names is refused", why and "own space" in why, why)
why = refusal('do.create(as_="c", own_key=arg.k, body={"kind": "X"})', '    k = Field(required=True)\n')
check("7 an own_key the agent sends is refused: the key is the tool's own, a literal", why and "literal" in why, why)
why = refusal('do.create(as_="c", own_key="Bad Key!", body={"kind": "X"})')
check("8 an own_key that is no short word is refused", why and "literal" in why, why)

# ── on the fake brain: the core's own key semantics ──────────────────────────────────────────────────────────────────────
press = json.loads(resolve(json.dumps(compiled(CREATE)["calls"]), B))
first = B.call_tool(press, caller="ann")
second = B.call_tool(press, caller="ann")
check("9 the same person pressing twice: one node; the second call applies nothing and answers it, existing",
      len(B.records) == 1 and second == [{"id": first[0]["id"], "rev": 1, "existing": True}], first, second, B.records)
other = B.call_tool(press, caller="bob")
check("10 another person's press makes that person's own node (the key is per caller)",
      len(B.records) == 2 and other[0]["id"] != first[0]["id"] and "existing" not in other[0], other)

# ── the core's own R2 check (core/api/mcp.py step_limits) on the installed calls, when its module loads here ──────────────────
try:
    from pkg.corepath import core_path
    sys.path.insert(0, os.path.dirname(core_path("api", "mcp.py")))
    import mcp                                               # noqa: E402
except Exception as e:                                       # no psycopg or the like on this machine: said, not failed
    print("skip 11-12 the core's step_limits does not load here: %s" % e)
else:
    tool_id = B.sid(SEED)
    calls = json.loads(resolve(json.dumps(compiled(CREATE)["calls"]), B))
    bad = mcp.step_limits("ann-id", calls, {}, False, tool_id, {}, calls)
    check("11 the core's R2 lets the installed calls run: the key in the tool's own prefix", bad == [], bad)
    bad = mcp.step_limits("ann-id", calls, {}, False, B.sid("tool:meetings/other_tool"), {}, calls)
    check("12 and refuses the same key in another tool's prefix", bad and "own prefix" in bad[0], bad)

# ── a record the person can take back and give again: existing="unend", {"$account": key}, do.end(on=it) ─────────────────────
REPRESS = ('do.create(as_="consent", own_key="consent", existing="unend", body={"kind": "AgentReadsMyCalls"}), '
           'do.link(Filed, frm="consent", to={"$account": "meetings"})')
body = compiled(REPRESS)
check("13 existing=\"unend\" compiles onto the keyed node op; the Filed link to {$account: meetings} is one core `in` link",
      body["calls"] == [{"op": "node", "as": "consent", "body": {"kind": "AgentReadsMyCalls"},
                         "key": "tool:@seed{tool:meetings/allow_agent}:consent", "existing": "unend"},
                        {"op": "link", "src": "consent", "dst": {"$account": "meetings"}, "kind": "in"}], body["calls"])
why = refusal('do.create(as_="c", existing="unend", body={"kind": "X"})')
check("14 existing without own_key is refused: a re-press is of the caller's own keyed record", why and "own_key" in why, why)
why = refusal('do.create(as_="c", own_key="c", existing="keep", body={"kind": "X"})')
check("15 existing other than \"unend\" is refused", why and "unend" in why, why)
why = refusal('do.create(as_="c", own_key="c", body={"kind": "X"}), do.link(About, frm="c", to={"$account": "meetings"})')
check("16 {$account} only as the dst of a Filed (core in) link", why and "$account" in why, why)
why = refusal('do.link(Filed, frm=arg.x, to={"$account": "meetings"})', '    x = Ref(Node, required=True)\n')
check("17 {$account} only from a record this tool creates", why and "$account" in why, why)
why = refusal('do.create(as_="c", own_key="c", body={"kind": "X"}), do.link(Filed, frm="c", to={"$account": "Bad Key"})')
check("18 {$account} names a key word", why and "$account" in why, why)


def stop(steps, on="AgentReadsMyCalls"):
    src = 'class StopAgent(Tool):\n    """Stop the agent reading my calls."""\n    on = %s\n    steps = [%s]\n' % (on, steps)
    tool = read_tool(ast.parse(src).body[0], "meetings.StopAgent")
    return tool_node(tool, "meetings.StopAgent", lambda n: n, LINKS.get, seed_key="tool:meetings/stop_agent")


body = stop('do.end(on=it, reason="revoked")')
check("19 do.end(on=it) ends the open record: {op: end, id: {$open: id}, reason}; the tool needs change on it",
      body["calls"] == [{"op": "end", "id": {"$open": "id"}, "reason": "revoked"}] and body.get("needs_change") is True
      and body["on"] == "AgentReadsMyCalls", body)
for n, (bad, name) in enumerate((('do.end(on=arg.x, reason="r")', "another record than the open one"),
                                  ('do.end(on=it, reason=arg.r)', "a reason the agent sends"))):
    src = 'class S(Tool):\n    """s"""\n    on = Node\n    x = Ref(Node, required=True)\n    r = Field(max=9, required=True)\n    steps = [%s]\n' % bad
    try:
        read_tool(ast.parse(src).body[0], "m.S"); why = None
    except Refused as e:
        why = str(e)
    check("20%s do.end refuses %s" % ("ab"[n], name), why and "do.end" in why, why)
from pkg.tools import held                                   # noqa: E402
try:
    from pkg.corepath import core_path
    sys.path.insert(0, os.path.dirname(core_path("api", "toolsession.py")))
    import toolsession                                       # noqa: E402
except Exception as e:                                       # said, not failed
    print("skip 21b the core's toolsession does not load here: %s" % e)
else:
    allow_calls = json.loads(resolve(json.dumps(compiled(REPRESS)["calls"]), FakeBrain()))
    probs = toolsession.tool_step_problems(allow_calls) + toolsession.tool_step_problems(body["calls"])
    check("21b the core's own toolstep.v1 check (tool_step_problems) takes Allow's and Stop's steps as compiled", probs == [], probs)
check("21 an end is an op of the core's write: the tool is not held for it", "no op" not in " ".join(held(body)), held(body))

# ── on the fake brain: press, revoke, re-press, revoke, each a call of its own (toolstep.v1) ────────────────
B2 = FakeBrain()
allow = json.loads(resolve(json.dumps(compiled(REPRESS)["calls"]), B2))
revoke = stop('do.end(on=it, reason="revoked")')["calls"]
ACC = {("ann", "meetings"): "acct:ann/meetings", ("bob", "meetings"): "acct:bob/meetings"}
first = B2.call_tool(allow, "ann", accounts=ACC); mine = first[0]["id"]
check("22 press: ann's own record, filed in her own meetings", "existing" not in first[0]
      and (mine, "acct:ann/meetings", "in") in B2.links and mine not in B2.ended, first)
B2.call_tool(revoke, "ann", open_id=mine)
check("23 revoke (Stop on the open record): ended, its filing kept", mine in B2.ended and (mine, "acct:ann/meetings", "in") in B2.links)
again = B2.call_tool(allow, "ann", accounts=ACC)
check("24 re-press: the same record unended, the link found (no 409, nothing rolled back), one record and one link",
      again[0]["id"] == mine and again[0]["existing"] and again[0]["unend"] and again[1].get("existing")
      and mine not in B2.ended and len(B2.records) == 1 and len([l for l in B2.links if l[0] == mine]) == 1, again)
B2.call_tool(revoke, "ann", open_id=mine)
check("25 revoke again: ended", mine in B2.ended)
try:
    B2.call_tool(revoke, "bob", open_id=mine); why = None
except ToolRefused as e:
    why = e.status
check("26 another person's Stop on ann's record: 403, nothing written", why == 403 and mine in B2.ended, why)
sys.exit(failed > 0)

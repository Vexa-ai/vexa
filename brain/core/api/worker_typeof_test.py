"""a Type at the operator's seed key type:<name> is used only when its current revision was
written by core_operator() itself. Another member of the operator's group, or a sealed automation's self-held identity, vouches
for content but its Type is refused: the worker's rulebook (type_of), and server.op_wrote for a Request's answer, the list orders
and the owner mark. No stand: the worker's own methods and server.op_wrote over fakes."""
import ast, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import worker as W
import seedkeys

ok = [True]
def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

OP = "99999999-0000-4000-8000-000000000001"        # core_operator()
MEMBER = "77348d32-0000-4000-8000-000000000002"    # a live member of the operator's group
HELD = "5e1f0000-0000-4000-8000-000000000003"      # a sealed automation's self-held identity
TERMS = {"derived": {"broken": {"links": {"has": 5}}}}

nodes = {}
def put(name, by): nodes[seedkeys.key_id(OP, "type:%s" % name)] = {"id": name, "by": by, "body": dict({"kind": "Type", "name": name}, **TERMS)}
put("ByOp", OP); put("ByMember", MEMBER); put("ByHeld", HELD)
W.read = lambda me, nid, *a, **k: nodes.get(nid)
W.body_of = lambda n: n.get("body", {}) if n else {}
vouch = {OP, MEMBER, HELD}                         # all three pass the old check (server.vouches)
W.S = types.SimpleNamespace(seedkeys=seedkeys, vouches=lambda by: by in vouch, Fail=Exception)
W.ST = types.SimpleNamespace(terms_of=lambda t: ((t or {}).get("derived") or {}).get("broken") or {}, with_aliases=lambda t: t)

s = object.__new__(W.Worker); s.op = OP; s.read_kinds = lambda types: []

check("a Type the operator wrote is used", s.type_of("ByOp").get("name") == "ByOp", s.type_of("ByOp"))
check("an operator-group member's Type is not used", s.type_of("ByMember") == {}, s.type_of("ByMember"))
check("a self-held identity's Type is not used", s.type_of("ByHeld") == {}, s.type_of("ByHeld"))
check("a missing Type reads as none", s.type_of("Nothing") == {})

def refused(name):
    try: s.rulebook({"type": name}, {}); return None
    except W.Refused as r: return str(r)
check("rulebook: the operator's Type gives the terms", refused("ByOp") is None, refused("ByOp"))
check("rulebook: a member's Type is refused", refused("ByMember") == "the step's type is not a Type the operator wrote", refused("ByMember"))
check("rulebook: a self-held identity's Type is refused", refused("ByHeld") == "the step's type is not a Type the operator wrote", refused("ByHeld"))

# server.op_wrote: the same exact writer for the server's Type reads (confirm.answer_of, reads.list_orders, reads.owned_by),
# taken from server.py as written and run over fakes (server.py itself needs the database pool to load)
src = open(HERE + "/server.py").read()
fn = next(f for f in ast.parse(src).body if isinstance(f, ast.FunctionDef) and f.name == "op_wrote")
server = types.SimpleNamespace(); env = {"seedkeys": types.SimpleNamespace(OPERATOR=OP)}
tree = ast.parse(""); tree.body = [fn]
exec(compile(tree, "server.py", "exec"), env)
server.op_wrote = env["op_wrote"]
env["op_writer"] = lambda by: by in (OP, MEMBER)   # membership, as core_operator_member answers outside a step
check("op_wrote: the operator", server.op_wrote(OP) is True)
check("op_wrote: a member of the operator's group is not the operator", server.op_wrote(MEMBER) is False)
check("op_wrote: a self-held identity is not the operator", server.op_wrote(HELD) is False)
check("op_wrote: nobody", server.op_wrote(None) is False)
env["op_writer"] = lambda by: False               # inside a step no writer is the operator
check("op_wrote: inside a step, not even the operator", server.op_wrote(OP) is False)

print("ALL PASS" if ok[0] else "SOME FAILED"); sys.exit(0 if ok[0] else 1)

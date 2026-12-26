"""Only the operator itself writes what the API trusts by name: a member of its group, or an identity that holds itself, does not (op_wrote)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import ast, os, sys, types

ok = [True]
def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

OP = "99999999-0000-4000-8000-000000000001"        # core_operator()
MEMBER = "77348d32-0000-4000-8000-000000000002"    # a live member of the operator's group
HELD = "5e1f0000-0000-4000-8000-000000000003"      # a sealed automation's self-held identity

src = open(os.path.join(BRAIN, "core", "api", "records", "writers.py")).read()
fn = next(f for f in ast.parse(src).body if isinstance(f, ast.FunctionDef) and f.name == "op_wrote")
server = types.SimpleNamespace(); env = {"seedkeys": types.SimpleNamespace(OPERATOR=OP), "keys": types.SimpleNamespace(OPERATOR=OP)}
tree = ast.parse(""); tree.body = [fn]
exec(compile(tree, "writers.py", "exec"), env)
server.op_wrote = env["op_wrote"]
env["op_writer"] = lambda by: by in (OP, MEMBER)   # membership, as core_operator_member answers outside a step
check("op_wrote: the operator", server.op_wrote(OP) is True)
check("op_wrote: a member of the operator's group is not the operator", server.op_wrote(MEMBER) is False)
check("op_wrote: a self-held identity is not the operator", server.op_wrote(HELD) is False)
check("op_wrote: nobody", server.op_wrote(None) is False)
env["op_writer"] = lambda by: False               # inside a step no writer is the operator
check("op_wrote: inside a step, not even the operator", server.op_wrote(OP) is False)

print("ALL PASS" if ok[0] else "SOME FAILED"); sys.exit(0 if ok[0] else 1)

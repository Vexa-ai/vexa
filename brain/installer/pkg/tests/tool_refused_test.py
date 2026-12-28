"""A Tool's refused sentence: the app's words for a press the core refuses (409, reason "refused").
Run from brain/: PYTHONPATH=. python3 installer/pkg/tests/tool_refused_test.py

1. refused = "<one plain sentence>" compiles to the Tool node's body.refused, whitespace folded; a tool without it has none.
2. Anything but a literal of 1 to 120 chars is refused at compile.
3. Spaces' share tools (add_to_space, share_call_in_space) say it.
"""
import ast, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from where import FULL as PACKAGES                                   # noqa: E402
from pkg.release import compile_package                     # noqa: E402
from pkg.read import from_disk                               # noqa: E402
from pkg.read import Refused                                 # noqa: E402
from pkg.words.tool import read_tool                   # noqa: E402
from pkg.words.tool_record import tool_node

FAILED = []


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  %s" % (why,)))
    if not ok:
        FAILED.append(name)


def body(src):
    cls = ast.parse(src).body[0]
    return tool_node(read_tool(cls, "test"), "test", lambda t: t, lambda n: 166 if n == "Cites" else None)


TOOL = '''class Pin(Tool):
    """Pin a record."""
    %s
    item = Ref(Node, required=True)
    steps = [do.fact(on=arg.item, body={"kind": "pin"})]
'''
b = body(TOOL % 'refused = "It cites a  private source"')
check("1. refused compiles to body.refused, whitespace folded", b.get("refused") == "It cites a private source", b.get("refused"))
check("1. a tool without refused has none", "refused" not in body(TOOL % ""))
for bad, why in (('refused = ""', "empty"), ('refused = "x" * 3', "not a literal"), ('refused = "%s"' % ("a" * 121), "over 120")):
    try:
        body(TOOL % bad)
        check("2. refused " + why + " is refused", False, "compiled")
    except Refused:
        check("2. refused " + why + " is refused", True)

out = compile_package(from_disk(PACKAGES), "spaces")
tools = {}
for k, v in out.items():
    if k.endswith(".json") and not k.endswith(".seed.json"):
        try:
            b = json.loads(v)
        except ValueError:
            continue
        if isinstance(b, dict) and b.get("kind") == "Tool":
            tools[b.get("name")] = b
for name in ("add_to_space", "share_call_in_space"):
    check("3. %s says refused" % name, (tools.get(name) or {}).get("refused") == "It cites a source this space cannot see",
          (tools.get(name) or {}).get("refused"))

print("\n%d failed" % len(FAILED) if FAILED else "\nall ok")
sys.exit(1 if FAILED else 0)

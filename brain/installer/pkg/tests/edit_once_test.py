"""A tool edits a record it does not make at most once: every edit names the revision read before the call, and the first edit moves
it on, so a second edit of the same record is refused as stale on every call. The installer refuses such a tool at compile.
Run from brain/: PYTHONPATH=. python3 installer/pkg/tests/edit_once_test.py
"""
import ast, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import where                                                 # noqa: E402,F401
from pkg.load import Refused                                 # noqa: E402
from pkg.tools import read_tool, tool_node                   # noqa: E402

FAILED = []


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  %s" % (why,)))
    if not ok:
        FAILED.append(name)


def body(src):
    cls = ast.parse(src).body[0]
    return tool_node(read_tool(cls, "test"), "test", lambda t: t, lambda n: None)


TOOL = '''class Rename(Tool):
    """Rename records."""
    %s
    x = Ref(Node, required=True)
    y = Ref(Node, required=True)
    name = Field(max=40, required=True)
    steps = [%s]
'''


def refused(src):
    try:
        body(src)
        return False
    except Refused as e:
        return "twice" in str(e)


check("the same argument's record edited twice is refused",
      refused(TOOL % ("", 'do.edit(on=arg.x, set={"name": arg.name}), do.edit(on=arg.x, set={"about": arg.name})')))
check("the same argument's record edited twice beside another is refused",
      refused(TOOL % ("", 'do.edit(on=arg.x, set={"name": arg.name}), do.edit(on=arg.y, set={"name": arg.name}), '
                          'do.edit(on=arg.x, set={"about": arg.name})')))
check("the open record edited twice is refused",
      refused(TOOL % ("on = Thing", 'do.edit(on=it, set={"name": arg.name}), do.edit(on=it, set={"about": arg.name})')))
b = body(TOOL % ("", 'do.edit(on=arg.x, set={"name": arg.name}), do.edit(on=arg.y, set={"name": arg.name})'))
check("two records edited once each compile, each at its own revision",
      [c["rev"] for c in b["calls"]] == [{"$in": "x_rev"}, {"$in": "y_rev"}], b["calls"])
b = body(TOOL % ("", 'do.create(as_="made", body={"kind": "Thing", "name": arg.name}), do.edit(on="made", set={"name": arg.name}), '
                     'do.edit(on="made", set={"about": arg.name})'))
check("a record the tool made is edited at the revisions it knows", [c.get("rev") for c in b["calls"][1:]] == [1, 2], b["calls"])

print("edit_once: %s" % ("FAILED %d" % len(FAILED) if FAILED else "ok"))
sys.exit(1 if FAILED else 0)

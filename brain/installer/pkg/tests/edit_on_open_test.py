"""In a tool with on, an edit changes only the open record: the core refuses a Tool whose edit names any other record when it is
written (core/api/tools/problems.py edits_off_the_open_node), so the installer refuses it at compile, before an install fails on it.
Run from brain/: PYTHONPATH=. python3 installer/pkg/tests/edit_on_open_test.py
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
    """Rename a record."""
    %s
    other = Ref(Node, required=True)
    name = Field(max=40, required=True)
    steps = [%s]
'''


def refused(src):
    try:
        body(src)
        return False
    except Refused:
        return True


check("an on tool editing a record named by an argument is refused",
      refused(TOOL % ('on = Thing', 'do.edit(on=arg.other, set={"name": arg.name})')))
check("an on tool editing a record it made is refused",
      refused(TOOL % ('on = Thing', 'do.create(as_="made", body={"kind": "Thing", "name": arg.name}), '
                                      'do.edit(on="made", set={"name": arg.name})')))
b = body(TOOL % ('on = Thing', 'do.edit(on=it, set={"name": arg.name})'))
check("an on tool editing the open record compiles", b["calls"][0]["id"] == {"$open": "id"}, b["calls"])
b = body(TOOL % ("", 'do.edit(on=arg.other, set={"name": arg.name})'))
check("a tool without on edits a record named by an argument", b["calls"][0]["id"] == {"$in": "other"}, b["calls"])

print("edit_on_open: %s" % ("FAILED %d" % len(FAILED) if FAILED else "ok"))
sys.exit(1 if FAILED else 0)

"""What a tool's edits compile to is an edit the core takes: an on tool edits only its open record, a record is edited at most
once a call unless the tool made it, and a record it made is edited at the revisions it knows. Anything else is refused at compile,
before an install would fail on it (core/api/tools/problems.py). Run from brain/: python3 installer/pkg/tests/edit_promises_test.py
"""
import ast, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where                                                 # noqa: E402,F401
from pkg.read import Refused                                 # noqa: E402
from pkg.words.tool import read_tool                         # noqa: E402
from pkg.words.tool_record import tool_node                  # noqa: E402

FAILED = []


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  %s" % (why,)))
    if not ok:
        FAILED.append(name)


TOOL = '''class Rename(Tool):
    """Rename records."""
    %s
    x = Ref(Node, required=True)
    y = Ref(Node, required=True)
    name = Field(max=40, required=True)
    steps = [%s]
'''


def calls(on, steps):
    cls = ast.parse(TOOL % (on, steps)).body[0]
    return tool_node(read_tool(cls, "test"), "test", lambda t: t, lambda n: None)["calls"]


def refused(on, steps, saying=""):
    try:
        calls(on, steps)
        return False
    except Refused as e:
        return saying in str(e)


MAKE = 'do.create(as_="made", body={"kind": "Thing", "name": arg.name})'

# an on tool edits its open record only
check("an on tool editing a record named by an argument is refused",
      refused("on = Thing", 'do.edit(on=arg.x, set={"name": arg.name})'))
check("an on tool editing a record it made is refused",
      refused("on = Thing", MAKE + ', do.edit(on="made", set={"name": arg.name})'))
c = calls("on = Thing", 'do.edit(on=it, set={"name": arg.name})')
check("an on tool editing the open record compiles", c[0]["id"] == {"$open": "id"}, c)
c = calls("", 'do.edit(on=arg.x, set={"name": arg.name})')
check("a tool without on edits a record named by an argument", c[0]["id"] == {"$in": "x"}, c)

# a record it did not make: once a call, at the revision read before the call
check("the same argument's record edited twice is refused",
      refused("", 'do.edit(on=arg.x, set={"name": arg.name}), do.edit(on=arg.x, set={"about": arg.name})', "twice"))
check("the same record edited twice beside another is refused",
      refused("", 'do.edit(on=arg.x, set={"name": arg.name}), do.edit(on=arg.y, set={"name": arg.name}), '
                  'do.edit(on=arg.x, set={"about": arg.name})', "twice"))
check("the open record edited twice is refused",
      refused("on = Thing", 'do.edit(on=it, set={"name": arg.name}), do.edit(on=it, set={"about": arg.name})', "twice"))
c = calls("", 'do.edit(on=arg.x, set={"name": arg.name}), do.edit(on=arg.y, set={"name": arg.name})')
check("two records edited once each compile, each at its own revision", [s["rev"] for s in c] == [{"$in": "x_rev"}, {"$in": "y_rev"}], c)

# a record it made: at the revisions it knows, never an input
c = calls("", MAKE + ', do.edit(on="made", set={"name": arg.name}), do.edit(on="made", set={"about": arg.name})')
check("a record the tool made is edited at revisions 1, then 2", [s.get("rev") for s in c[1:]] == [1, 2], c)
check("an edit on a name no earlier step made is refused", refused("", 'do.edit(on="made", set={"name": arg.name})'))

print("edit_promises: %s" % ("FAILED %d" % len(FAILED) if FAILED else "ok"))
sys.exit(1 if FAILED else 0)

"""Move(frm=..., to=..., by="<Tool>") (pkg/flows.py, pkg/compiler.py add_types): a move only that declared Tool of the same package
makes. Its generic move tool is not compiled, `by` rides on the flow data (Kind base), and the stage contract keeps the move, so
records already past it stay valid. A `by` that names no Tool of the package is refused at compile.

What it does not do: the core's Kind/2 stage check ({"moves": {"to": {S: [from..]}}}) knows no writer, so anyone who may change
the record can still write that stage directly. That needs a core change.

    python3 installer/pkg/tests/move_by_test.py
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg.load import Refused                                 # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

real = from_disk(PACKAGES)

THINGS = '''"""Things: a record on a flow whose close move only its own tool makes."""
from pkg import Field, Ref, Node, Access, Flow, Stage, Move, Tool, do, arg, Package
from base import TheGroup


class life(Flow):
    """open, maybe held, then closed."""
    open = Stage("active", start=True)
    held = Stage("resting")
    closed = Stage("final")
    hold = Move(frm="open", to="held")
    close = Move(frm=["open", "held"], to="closed", BY)


class Thing(Node):
    """a thing"""
    flow = life
    name = Field(max=40)
    access = Access(see=TheGroup, change=TheGroup)


class CloseThing(Tool):
    """Close a thing, saying why."""
    thing = Ref(Thing, required=True)
    why = Field(max=200, required=True)
    was = Field(values=["open", "held"], required=True)
    steps = [do.edit(on=arg.thing, set={"stage": "closed"}, expect={"stage": arg.was}),
             do.fact(on=arg.thing, body={"kind": "moved", "move": "close", "to": "closed", "why": arg.why})]

package = Package("Things", "1.0.0", uses={"Base": "^1.0"})
'''


def tree(by):
    extra = {"things": {"package.py": THINGS.replace("BY", by).encode()}}
    def files_of(name):
        return extra[name] if name in extra else real(name)
    files_of.names = lambda: list(real.names()) + list(extra)
    return files_of


def compiled(by):
    try:
        return compile_package(tree(by), "things"), None
    except Refused as e:
        return None, str(e)


out, why = compiled('by="CloseThing"')
check("1 a by that names a Tool of the package compiles", out is not None, why)
release = json.loads(out["release.json"])
check("2 its generic move tool is gone; the other move keeps its own", "close_life" not in release["tools"] and "hold_life" in release["tools"],
      release["tools"])
check("3 the declared tool is offered", "close_thing" in release["tools"], release["tools"])
kind = json.loads(out["kinds/Thing.json"])
check("4 the stage contract keeps the move (records already closed stay valid)", kind["moves"]["to"].get("closed") == ["open", "held"], kind["moves"])
check("5 by rides on the flow data", kind["base"]["flow"]["moves"]["close"].get("by") == "CloseThing", kind["base"]["flow"]["moves"])

out, why = compiled('by="NoSuchTool"')
check("6 a by that names no Tool of the package is refused", why and "NoSuchTool" in why and "no Tool" in why, why)
out, why = compiled('by="Pin"')
check("7 another package's Tool (Shell's Pin) is no Tool of this package", why and "Pin" in why, why)
out, why = compiled('by="closeThing"')
check("8 by is a Tool class name", why and "by names a Tool" in why, why)
out, why = compiled('by=CloseThing')
check("9 by is text, not a name", why and "literal" in why, why)

out, _ = compiled('lease="take"')
check("10 without by, the generic move tool is compiled as before", out and "close_life" in json.loads(out["release.json"])["tools"])

print("move_by: %s" % ("FAILED %d" % failed if failed else "ok"))
sys.exit(1 if failed else 0)

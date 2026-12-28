"""The clock value (read/values.py now_value): now(), now(days=N), now(minutes=N) in an Automation's values, now() and now(minutes=N)
in a Tool's step values; what each compiles to, and what the compiler refuses.

    python3 installer/pkg/tests/now_minutes_test.py
"""
import ast, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.release import compile_package                     # noqa: E402
from pkg.read import from_disk                               # noqa: E402
from pkg.read import Refused                                 # noqa: E402
from pkg.words.tool import read_tool                   # noqa: E402
from pkg.words.tool_record import tool_node

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))


# ── in a Tool ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def compiled(steps):
    src = 'class Snooze(Tool):\n    """Snooze the open record."""\n    on = Node\n    steps = [%s]\n' % steps
    return tool_node(read_tool(ast.parse(src).body[0], "t.Snooze"), "t.Snooze", lambda n: n, {}.get, seed_key="tool:t/snooze")


def refusal(steps):
    try:
        compiled(steps)
        return None
    except Refused as e:
        return str(e)


body = compiled('do.edit(on=it, set={"until": now(minutes=30), "at": now()})')
check("1 a tool's now(minutes=N) and now() compile to the clock values",
      body["calls"][0]["set"] == {"until": {"now": "time", "plus_minutes": 30}, "at": {"now": "time"}}, body["calls"])
body = compiled('do.create(as_="r", body={"kind": "X", "due": now(minutes=5)})')
check("2 in a create's body too", body["calls"][0]["body"]["due"] == {"now": "time", "plus_minutes": 5}, body["calls"])
for i, (src, word) in enumerate([("now(minutes=0)", "at least 1"), ("now(minutes=1.5)", "whole number"), ("now(minutes=True)", "whole number"),
                                 ("now(minutes=-3)", "at least 1"), ("now(days=1)", "minutes"), ("now(5)", "keywords only"),
                                 ("now(minutes=5, days=1)", "one of them"), ("now(hours=1)", "minutes")]):
    why = refusal('do.edit(on=it, set={"until": %s})' % src)
    check("5.%d a tool's %s is refused" % (i, src), why and word in why, why)

# ── in an Automation ─────────────────────────────────────────────────────────────────────────────────────────────────────
real = from_disk(PACKAGES)
PKG = '''"""Clock: automations that write the worker's time."""
from pkg import Field, Node, Access, Collection, Automation, Tool, do, it, create_on, now, Package
from base import TheGroup


class Reminder(Node):
    """A reminder."""
    due = Field(max=40)
    access = Access(see=TheGroup, change=TheGroup)


class Things(Collection): pass


class Due(Automation):
    """sets each new reminder's due"""
    scope = Things
    trigger = create_on(kind="Reminder")
    steps = [do.set_field(on="record", field="due", value=VALUE)]
    interval = 3600

package = Package("Clock", "1.0.0", uses={"Base": "^1.0"})
'''


def automation(value):
    extra = {"clock": {"package.py": PKG.replace("VALUE", value).encode()}}
    files_of = lambda name: extra[name] if name in extra else real(name)
    files_of.names = lambda: list(real.names()) + list(extra)
    try:
        out = compile_package(files_of, "clock")
    except Refused as e:
        return None, str(e)
    for v in out.values():
        try: b = json.loads(v)
        except Exception: continue
        if isinstance(b, dict) and b.get("trigger") and b.get("steps"):
            return b, None
    return None, "no automation in %s" % list(out)


for i, (src, want) in enumerate([("now()", {"now": "time"}), ("now(days=7)", {"now": "time", "plus_days": 7}),
                                 ("now(minutes=15)", {"now": "time", "plus_minutes": 15})]):
    b, why = automation(src)
    step = (b or {}).get("steps", [{}])[0]
    check("6.%d an automation's %s compiles to %s" % (i, src, want), why is None and step.get("value") == want, why, step)
for i, (src, word) in enumerate([("now(minutes=5, days=1)", "one of them"), ("now(minutes=0)", "at least 1"),
                                 ("now(days=2.5)", "whole number"), ("now(weeks=1)", "days")]):
    _, why = automation(src)
    check("9.%d an automation's %s is refused" % (i, src), why and word in why, why)
sys.exit(failed > 0)

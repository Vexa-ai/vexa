"""The clock value (pkg/load.py now_value): now(), now(days=N), now(minutes=N) in an Automation's values, now() and now(minutes=N)
in a Tool's step values; what each compiles to, what the compiler refuses, and the hold while the pinned core takes no
plus_minutes (core/now-minutes).

    python3 installer/pkg/tests/now_minutes_test.py
"""
import ast, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg import automations                                  # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg.load import Refused                                 # noqa: E402
from pkg import livecore                                     # noqa: E402
from pkg.tools import read_tool, tool_node, held, FILL_NOW   # noqa: E402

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
check("3 held exactly while the pinned core's tool session takes no now (core/now-minutes)",
      any("now-minutes" in w for w in held(body)) != livecore.runs(*FILL_NOW), held(body))
check("4 a tool with no clock value is not held for it", not any("now-minutes" in w for w in held(compiled('do.create(as_="r", body={"kind": "X"})'))))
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
b, _ = automation("now(minutes=15)")
check("7 an automation with plus_minutes is held exactly while the pinned core takes none (core/now-minutes)",
      bool(b) and any("plus_minutes" in w for w in automations.held(b)) != livecore.runs(*automations.NOW_MINUTES),
      b and automations.held(b))
b, _ = automation("now(days=7)")
check("8 plus_days is not held for it", bool(b) and not any("plus_minutes" in w for w in automations.held(b)), b and automations.held(b))
for i, (src, word) in enumerate([("now(minutes=5, days=1)", "one of them"), ("now(minutes=0)", "at least 1"),
                                 ("now(days=2.5)", "whole number"), ("now(weeks=1)", "days")]):
    _, why = automation(src)
    check("9.%d an automation's %s is refused" % (i, src), why and word in why, why)

# ── the holds read the brain's core as livecore does, never a bare text a comment could hold ─────────────────────────────────
check("10 the tool hold's marker is the core's fill_now, read through livecore", FILL_NOW == ("api/toolsession.py", "def fill_now("))
check("11 the automation hold's marker is the core's check_now", automations.NOW_MINUTES == ("api/automations.py", "def check_now("))
saved = dict(livecore.LIVE)
livecore.LIVE.update(origin="https://brain.invalid", build="")      # a brain in use that does not answer: fail-closed
try:
    check("12 against a live brain whose build is unknown, a tool with now() is held (fail-closed)",
          any("now-minutes" in w for w in held(compiled('do.edit(on=it, set={"until": now(minutes=5)})'))))
    b, _ = automation("now(minutes=15)")
    check("13 and so is an automation with plus_minutes", bool(b) and any("plus_minutes" in w for w in automations.held(b)))
finally:
    livecore.LIVE.clear(); livecore.LIVE.update(saved)
sys.exit(failed > 0)

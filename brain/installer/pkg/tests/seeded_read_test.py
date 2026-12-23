"""<Seeded>.<field>: a Seeded record's body field read at load where a step needs the same text, so a practiced job's name is
written once, in its JobPractice's body. Read from the package's own Seeded, from one it imports from another package, and in a
template's default; refused: a field the body does not hold, a field that is no literal text, a name that is no Seeded.
python3 installer/pkg/tests/seeded_read_test.py"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg import load as L
from pkg.load import Refused
from pkg.corepath import packages_root

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

def refused(f):
    try: f(); return None
    except Refused as e: return str(e)

LIB = '''"""lib"""
from pkg import StepTemplate, Param, Seeded, Collection, Tool, Ref, Node, do, arg, text_file, Package
from base import About

class Records(Collection): pass

class RecapPractice(Seeded):
    """the practice"""
    kind = Practice
    inside = Records
    body = {"job": "Recap this call", "role": "meetings", "version": 1}

class MakeJob(StepTemplate):
    """a waiting job, named by its practice unless told"""
    about = Param()
    title = Param(default=RecapPractice.job)
    steps = [do.create(as_="job", body={"kind": "AgentJob", "title": title, "about": about, "how": f"Follow {title}."})]

class Own(Tool):
    """its own practice, declared above"""
    x = Ref(Node, required=True)
    steps = [do.create(as_="job", body={"kind": "AgentJob", "title": RecapPractice.job, "about": arg.x})]

class Find(Tool):
    """a find on a practice declared below it"""
    steps = [do.find(kind="Practice", where={"all": [{"path": "record.job", "op": "eq", "value": Later.job}]})]

class Later(Seeded):
    """declared below the tool that reads it"""
    kind = Practice
    inside = Records
    body = {"job": "Next moves", "role": "any"}

package = Package("Lib", "1.0.0")
'''

def app(steps, imports="from lib import MakeJob, RecapPractice"):
    return '''"""app"""
from pkg import Tool, Ref, Node, do, arg, Package
%s

class Go(Tool):
    """go"""
    x = Ref(Node, required=True)
    steps = %s

package = Package("App", "1.0.0", uses={"Lib": "^1.0"})
''' % (imports, steps)

def pkg(name, src, libs=None):
    t = (lambda folder, cls: libs[folder].templates.get(cls)) if libs is not None else None
    s = (lambda folder, cls: libs[folder].seeded_bodies.get(cls)) if libs is not None else None
    return L.load(name, {"package.py": src.encode()}, templates=t, seeded=s)

lib = pkg("lib", LIB)
own = lib.tools["Own"].steps + lib.tools["Find"].steps
check("1 same package: X.field is the body's text, in a create's body and a find's value, a Seeded declared below the tool too",
      own[0].args["body"]["title"] == "Recap this call"
      and own[1].args["where"] == {"all": [{"path": "record.job", "op": "eq", "value": "Next moves"}]}, [s.args for s in own])

a = pkg("app", app('[do.use(MakeJob, about=arg.x, title=RecapPractice.job)]'), {"lib": lib})
body = a.tools["Go"].steps[0].args["body"]
check("2 another package: an imported Seeded's field, given to a template parameter, then joined in its f-string",
      body["title"] == "Recap this call" and body["how"] == "Follow Recap this call.", body)
d = pkg("app", app('[do.use(MakeJob, about=arg.x)]', imports="from lib import MakeJob"), {"lib": lib})
body = d.tools["Go"].steps[0].args["body"]
check("3 a template's default reads its own package's Seeded, used from another package that never imports it",
      body["title"] == "Recap this call" and body["how"] == "Follow Recap this call." and "RecapPractice" not in d.imports, body)
direct = pkg("app", app('[do.find(kind="Practice", where={"all": [{"path": "record.job", "op": "eq", "value": RecapPractice.job}]})]'), {"lib": lib})
check("3a another package's Seeded read directly in a tool's step (no template)",
      direct.tools["Go"].steps[0].args["where"]["all"][0]["value"] == "Recap this call")

why = refused(lambda: pkg("app", app('[do.use(MakeJob, about=arg.x, title=RecapPractice.jobb)]'), {"lib": lib})) or ""
check("4 refused at load: a field the Seeded's body does not hold, named", "RecapPractice.jobb" in why and "has no jobb" in why, why)
why = refused(lambda: pkg("lib", LIB.replace('"value": Later.job', '"value": Later.title'))) or ""
check("4a refused the same in the package's own Seeded", "Later's body has no title" in why, why)
why = refused(lambda: pkg("app", app('[do.use(MakeJob, about=arg.x, title=RecapPractice.version)]'), {"lib": lib})) or ""
check("5 refused: a field that is no literal text", "only a literal text" in why, why)
why = refused(lambda: pkg("app", app('[do.use(MakeJob, about=arg.x, title=MakeJob.title)]'), {"lib": lib})) or ""
check("6 refused: a name that is no Seeded of the package it comes from", "is not a Seeded of lib" in why, why)
why = refused(lambda: pkg("app", app('[do.use(MakeJob, about=arg.x, title=Nowhere.job)]'), {"lib": lib})) or ""
check("6a refused: a name the package neither declares nor imports", "not a Seeded this package declares or imports" in why, why)
plain = pkg("app", app('[do.find(kind="Practice", where={"all": [{"path": "record.job", "op": "eq", "value": RecapPractice.job}]})]'))
check("7 a load with no resolver leaves a tool reading another package's Seeded unread", plain.unexpanded == ["Go"] and "Go" not in plain.tools)

# The real packages: every practiced job of Calls and Meetings is named by its practice, and compiles to the text it typed before
from pkg.compiler import compile_package
from pkg.disk import from_disk
ROOT = packages_root()
calls = compile_package(from_disk(ROOT), "calls")
meetings = compile_package(from_disk(ROOT), "meetings")
def part(parts, end):
    return json.loads(next(v for k, v in parts.items() if k.endswith(end)))
def bodies(parts, end):
    j = part(parts, end)
    steps = j.get("steps") or (j.get("calls") or j.get("body", {}).get("calls"))
    return [s.get("body") for s in steps if isinstance(s.get("body"), dict) and s["body"].get("kind") == "AgentJob"]
named = {"Recap this call": [(calls, "automations/recap-when-done.json"), (meetings, "automations/recap-from-hook.json"),
                             (meetings, "automations/recap-from-sweep.json"), (meetings, "automations/recap-from-history.json")],
         "Link this call's people": [(meetings, "automations/participants-from-sweep.json")]}   # PeopleAgainEveryHour is removed
TYPED = set()   # PeopleAgainEveryHour, the last typed one, is removed
for title, where in named.items():
    for parts, end in where:
        b = bodies(parts, end)
        check("8 %s: its job titled %s, its how naming that practice" % (end, title),
              len(b) == 1 and b[0]["title"] == title and "whose job is %s and" % title in b[0]["how"], b)
ff = bodies(meetings, "automations/follow-from-hook.json")
check("8a FollowFromHook: titled Follow this call, its how naming the practice Follow a live call",
      ff[0]["title"] == "Follow this call" and "whose job is Follow a live call and" in ff[0]["how"], ff)
src = {n: open(os.path.join(ROOT, d, "package.py")).read() for n, d in (("calls", "3_calls"), ("meetings", "2_meetings"))}
check("9 the names are typed once, in the practices' bodies: no do.use(MakeAgentJob, title=\"<a practice's job>\") left",
      all('title="%s"' % t not in s for t in named for n, s in src.items() if (n, t) not in TYPED) and 'job="Follow a live call"' not in src["meetings"]
      and '"value": "Next moves"' not in src["calls"] and '"value": "Follow a live call"' not in src["calls"])
sys.exit(failed > 0)

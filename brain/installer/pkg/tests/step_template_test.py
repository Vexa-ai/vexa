"""A StepTemplate is a named list of steps with parameters: one package declares it, any package that uses it imports it the way it
imports a Type and writes do.use(T, <param>=<value>), and the load puts T's steps there, filled in, before any reader sees them.
Refused: an unknown parameter, a missing one, a template that uses itself. python3 installer/pkg/tests/step_template_test.py"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg import load as L
from pkg.load import Refused
from pkg.corepath import packages_root

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

LIB = '''"""lib"""
from pkg import StepTemplate, Param, Tool, Field, do, arg, Package
from base import About

class MakeJob(StepTemplate):
    """a waiting job About a record"""
    title = Param()
    about = Param()
    on = Param()
    handle = Param(default="job")
    note = Param(default=None)
    steps = [do.create(as_=handle, body={"kind": "AgentJob", "title": title, "about": about, "note": note,
                                         "how": f"Do {title} for the {on}."}),
             do.link(About, frm=handle, to=about)]

package = Package("Lib", "1.0.0")
'''

def pkg(name, src, libs=None):
    resolve = (lambda folder, cls: libs[folder].templates.get(cls)) if libs is not None else None
    return L.load(name, {"package.py": src.encode()}, templates=resolve)

def app(steps, more="", imports="from lib import MakeJob"):
    return '''"""app"""
from pkg import Tool, Field, Ref, Node, do, arg, Package
%s
%s
class Go(Tool):
    """go"""
    x = Ref(Node, required=True)
    steps = %s

package = Package("App", "1.0.0", uses={"Lib": "^1.0"})
''' % (imports, more, steps)

def refused(f):
    try: f(); return None
    except Refused as e: return str(e)

lib = pkg("lib", LIB)
check("1 a StepTemplate is read as data: its parameters and steps, nothing else of the package", list(lib.templates) == ["MakeJob"]
      and list(lib.templates["MakeJob"].params) == ["title", "about", "on", "handle", "note"] and not lib.tools and not lib.classes)

a = pkg("app", app('[do.use(MakeJob, title="Recap", about=arg.x, on="Meeting"), do.fact(on="job", body={"kind": "seen"})]'), {"lib": lib})
steps = a.tools["Go"].steps
check("2 do.use is its template's steps, in place, then the steps after it", [s.action for s in steps] == ["create", "link", "fact"], steps)
check("2a parameters filled in: arg values stay the tool's own, an f-string becomes one text, a default its value",
      steps[0].args == {"as_": "job", "body": {"kind": "AgentJob", "title": "Recap", "about": {"$in": "x"}, "how": "Do Recap for the Meeting."}},
      steps[0].args)
check("2b a Param(default=None) left out leaves out the entry it fills (note)", "note" not in steps[0].args["body"])
check("2c the template's own class (About) comes to the using package as an import of what it means there",
      steps[1].link_kind == "About" and a.imports["About"] == ("base", "About") and steps[1].args == {"frm": "job", "to": {"$in": "x"}})

b = pkg("app", app('[do.use(MakeJob, title="Recap", about=arg.x, on="Meeting", handle="j", note="n")]'), {"lib": lib})
check("3 an optional parameter given: its value", b.tools["Go"].steps[0].args["as_"] == "j" and b.tools["Go"].steps[1].args["frm"] == "j"
      and b.tools["Go"].steps[0].args["body"]["note"] == "n")

same = pkg("lib", LIB.replace('package = Package', '''class Go(Tool):
    """go"""
    x = Field(max=10, required=True)
    steps = [do.use(MakeJob, title="T", about=arg.x, on="Thing")]

package = Package'''))
check("4 a package uses its own template, with no resolver", [s.action for s in same.tools["Go"].steps] == ["create", "link"])

check("5 refused: an unknown parameter", "no parameter colour" in (refused(lambda: pkg("app", app(
    '[do.use(MakeJob, title="T", about=arg.x, on="M", colour="red")]'), {"lib": lib})) or ""))
check("6 refused: a missing parameter", "on is required" in (refused(lambda: pkg("app", app(
    '[do.use(MakeJob, title="T", about=arg.x)]'), {"lib": lib})) or ""))
SELF = LIB.replace('do.link(About, frm=handle, to=about)]', 'do.link(About, frm=handle, to=about), do.use(MakeJob, title=title, about=about, on=on)]')
check("7 refused: a template that uses itself, where it is declared", "uses itself" in (refused(lambda: pkg("lib", SELF)) or ""))
LOOP = LIB.replace('package = Package', '''class Other(StepTemplate):
    """the other"""
    t = Param()
    steps = [do.use(MakeJob, title=t, about=t, on=t)]

package = Package''').replace('do.link(About, frm=handle, to=about)]', 'do.link(About, frm=handle, to=about), do.use(Other, t=title)]')
check("7a refused: a template that uses itself through another", "uses itself" in (refused(lambda: pkg("lib", LOOP)) or ""))
check("8 refused: do.use of what is no template", "not a StepTemplate" in (refused(lambda: pkg("app", app(
    '[do.use(Nope, title="T")]', imports="from lib import Nope"), {"lib": lib})) or ""))
check("9 refused: an f-string part given a value that is no literal text", "f-string" in (refused(lambda: pkg("app", app(
    '[do.use(MakeJob, title=arg.x, about=arg.x, on="M")]'), {"lib": lib})) or ""))
check("10 refused: the template's About is something else in the using package", "here" in (refused(lambda: pkg("app", app(
    '[do.use(MakeJob, title="T", about=arg.x, on="M")]', imports="from lib import MakeJob\nfrom other import About"), {"lib": lib})) or ""))
bad = LIB.replace("about = Param()", "about = Param(1, 2)")
check("11 refused: Param takes a default only", refused(lambda: pkg("lib", bad)) is not None)

plain = pkg("app", app('[do.use(MakeJob, title="Recap", about=arg.x, on="Meeting")]'))
check("12 a load with no resolver (one that needs only the Package line) leaves a tool using another package's template unread",
      plain.unexpanded == ["Go"] and "Go" not in plain.tools and plain.line["name"] == "App")

# The real packages: Jobs' MakeAgentJob in Calls' recap_again compiles to the job it wrote by hand, role any.
from pkg.compiler import compile_package
from pkg.disk import from_disk
ROOT = packages_root()
parts = compile_package(from_disk(ROOT), "calls")
tool = json.loads(next(v for k, v in parts.items() if k.endswith("recap_again.json") and not k.endswith(".seed.json")))
calls = tool.get("calls") or tool.get("body", {}).get("calls")
create = next(c for c in calls if c["op"] == "node")
check("13 Calls' recap_again: MakeAgentJob's create, its role meetings passed through, the practice how as it was typed",
      create == {"op": "node", "as": "job", "body": {"kind": "AgentJob", "title": "Recap this call", "role": "meetings", "stage": "waiting",
                                                       "about": {"$in": "meeting"},
                                                       "how": "Follow your practice: find kind JobPractice whose job is Recap this call and read it with job_rules; do what its base says, and its rules in use, which win over the base where they disagree, for the Meeting this Job is About."}},
      create)
check("13a then its About link", [c["op"] for c in calls] == ["node", "link"], calls)
# Jobs' own MakeAgentJob: role is a Param, "any" when left out, the value given when given
jobs = L.load("jobs", from_disk(ROOT)("jobs"))
def made(extra):
    a = pkg("app", app('[do.use(MakeAgentJob, title="T", about=arg.x, practice="M", handle="job", link=About%s)]' % extra,
                       imports="from jobs import MakeAgentJob\nfrom base import About"), {"jobs": jobs})
    return a.tools["Go"].steps[0].args["body"]["role"]
check("14 MakeAgentJob's role defaults to any", made("") == "any")
check("14a a role given flows through", made(', role="meetings"') == "meetings")
# An automation's shape (row 44): handle and link left out leave out the create's as and the link step; in_, key, a **fields
# spread before the how, and about left out (neither in the body nor linked)
import ast
from pkg import templates as T
host = pkg("app", app('[do.create(as_="x", body={"kind": "X"})]', imports="from jobs import MakeAgentJob"), {"jobs": jobs})
def automation_use(extra):
    use = ast.parse('do.use(MakeAgentJob, title="T", practice="M", role="r", in_=C, key=K%s)' % extra).body[0].value
    return [ast.unparse(x) for x in T.expand([use], host, lambda folder, cls: jobs.templates.get(cls), "test", ())]
HOW = "Follow your practice: find kind JobPractice whose job is T and read it with job_rules; do what its base says, and its rules in use, which win over the base where they disagree, for the M this Job is About."
st = automation_use(', fields={"vexa_id": V}')
check("15 handle and link left out: one create, no as, no link; about left out, the fields spread before the how",
      st == ["do.create(in_=C, key=K, body={'kind': 'AgentJob', 'title': 'T', 'role': 'r', 'stage': 'waiting', 'vexa_id': V, 'how': %r})" % HOW], st)
check("15a fields left out adds nothing",
      automation_use("") == ["do.create(in_=C, key=K, body={'kind': 'AgentJob', 'title': 'T', 'role': 'r', 'stage': 'waiting', 'how': %r})" % HOW])
# The real automations: Calls' RecapWhenDone and Meetings' RecapFromHook compile to the job they wrote by hand
how = ("Follow your practice: find kind JobPractice whose job is Recap this call and read it with job_rules; do what its base says, "
       "and its rules in use, which win over the base where they disagree, for the Meeting this Job is About.")
auto = json.loads(next(v for k, v in parts.items() if k.endswith("automations/recap-when-done.json")))
check("16 Calls' RecapWhenDone: one keyed create in CallRecords, About in its body, no link",
      auto["steps"] == [{"action": "create", "in": "@seed:collection:calls/call-records", "key": {"copy": "node"},
                         "body": {"kind": "AgentJob", "title": "Recap this call", "role": "meetings", "stage": "waiting",
                                  "about": {"copy": "node"}, "how": how}}], auto["steps"])
mparts = compile_package(from_disk(ROOT), "meetings")
for name in ("recap-from-hook", "recap-from-sweep", "recap-from-history"):
    steps = json.loads(next(v for k, v in mparts.items() if k.endswith("automations/%s.json" % name)))["steps"]
    create, link = steps[-2], steps[-1]
    check("17 Meetings' %s: the keyed recap create (vexa_id, the practice how) then its own About link" % name,
          create["action"] == "create" and list(create) == ["action", "in", "key", "body"] and create["key"]["prefix"] == "vexa_recap"
          and list(create["body"]) == ["kind", "title", "role", "stage", "vexa_id", "how"] and create["body"]["how"] == how
          and link["action"] == "link" and link["kind"] == 103 and link["src"] == create["key"], steps[-2:])
check("18 a load with no resolver leaves an automation unread whose own template uses another package's",
      "RecapFromSweep" in L.load("meetings", from_disk(ROOT)("meetings")).unexpanded)

# None leaves out only a Param(default=None). A step whose positional argument is a parameter left out is
# dropped only when that parameter defaults to None; a required one missing, or None given where None is not the default, is refused.
DROP = LIB.replace('note = Param(default=None)', 'note = Param(default=None)\n    link = Param(default=None)\n    kept = Param(default=About)\n    must = Param()')
DROP = DROP.replace('do.link(About, frm=handle, to=about)]', 'do.link(link, frm=handle, to=about), do.link(kept, frm=handle, to=about), do.link(must, frm=handle, to=about)]')
dlib = pkg("lib", DROP)
def go(extra):
    return pkg("app", app('[do.use(MakeJob, title="T", about=arg.x, on="M"%s)]' % extra), {"lib": dlib})
st = go(', must=About').tools["Go"].steps
check("19 an optional Param(default=None) left out drops the step it is the positional argument of; the others stay",
      [(s.action, s.link_kind) for s in st] == [("create", None), ("link", "About"), ("link", "About")], [(s.action, s.link_kind) for s in st])
st = go(', must=About, link=None').tools["Go"].steps
check("19a given None, a Param(default=None) drops it the same way", [s.action for s in st] == ["create", "link", "link"], st)
check("19b given a value, it is kept", [s.action for s in go(', must=About, link=About').tools["Go"].steps] == ["create", "link", "link", "link"])
why = refused(lambda: go('')) or ""
check("20 refused: a required parameter missing, never a step dropped", "must is required" in why, why)
why = refused(lambda: go(', must=None')) or ""
check("20a refused: a required parameter given None, with a clear message", "must is required, and None leaves nothing out" in why, why)
why = refused(lambda: go(', must=About, kept=None')) or ""
check("20b refused: None given where the default is not None (kept defaults to About)",
      "kept given None, and None is not its default (About)" in why, why)
why = refused(lambda: go(', must=About, handle=None')) or ""
check("20c refused the same for a keyword it fills (handle defaults to job)", "handle given None, and None is not its default ('job')" in why, why)
# A default that names a parameter declared before it, and more how text: Meetings' FollowFromHook
use = ast.parse('do.use(MakeAgentJob, title="Follow this call", job="Follow a live call", practice="Meeting", more=" Then X.", in_=C, key=K)').body[0].value
st = [ast.unparse(x) for x in T.expand([use], host, lambda folder, cls: jobs.templates.get(cls), "test", ())]
check("21 job names the practice when it is not the title, and more follows the practice sentence",
      "'title': 'Follow this call'" in st[0] and "whose job is Follow a live call and" in st[0] and "this Job is About. Then X.'" in st[0], st)
ff = json.loads(next(v for k, v in mparts.items() if k.endswith("automations/follow-from-hook.json")))["steps"]
pp = json.loads(next(v for k, v in mparts.items() if k.endswith("automations/participants-from-sweep.json")))["steps"]
check("22 Meetings' FollowFromHook and ParticipantsFromSweep: the keyed create (vexa_id, the practice how), then their own About link",
      [s["action"] for s in ff] == ["create", "link"] and ff[0]["key"]["prefix"] == "vexa_follow" and ff[1]["src"] == ff[0]["key"]
      and list(ff[0]["body"]) == ["kind", "title", "role", "stage", "vexa_id", "how"] and ff[0]["body"]["title"] == "Follow this call"
      and ff[0]["body"]["how"].startswith("Follow your practice: find kind JobPractice whose job is Follow a live call and read it with job_rules;")
      and pp[4]["action"] == "create" and pp[4]["key"]["prefix"] == "vexa_people" and pp[5]["src"] == pp[4]["key"]
      and pp[4]["body"]["how"] == how.replace("Recap this call", "Link this call's people"), ff, pp[4:6])
# A Param(default=None, tool=True) is left out by an automation, but a Tool's do.use must give it: MakeAgentJob's
# handle and link, so a tool that forgets link=About fails at compile instead of making an unlinked job
def tool_use(extra):
    return pkg("app", app('[do.use(MakeAgentJob, title="T", about=arg.x, practice="M"%s)]' % extra,
                          imports="from jobs import MakeAgentJob\nfrom base import About"), {"jobs": jobs})
why = refused(lambda: tool_use(', handle="job"')) or ""
check("23 refused: MakeAgentJob in a Tool without link", "in a Tool must give link" in why, why)
why = refused(lambda: tool_use('')) or ""
check("23a refused: MakeAgentJob in a Tool without handle or link, both named", "must give handle, link" in why, why)
why = refused(lambda: tool_use(', handle="job", link=None')) or ""
check("23b refused: None is not giving it", "in a Tool must give link" in why, why)
check("23c given both, it compiles", [s.action for s in tool_use(', handle="job", link=About').tools["Go"].steps] == ["create", "link"])
check("23d an automation still leaves them out (the same expand as 15)", len(automation_use("")) == 1)
why = refused(lambda: pkg("lib", LIB.replace('note = Param(default=None)', 'note = Param(default=None, tool="yes")'))) or ""
check("23e Param(..., tool=True) is the only tool= form", "tool=True) is the only tool= form" in why, why)
# Audit row 50: a job About a record its own tool made. That record has no id a body can hold, so link_to names it by its handle and
# about is left out: no about in the body, the link to the handle. Left out, link_to is about (every other use, unchanged)
def made_here(extra):
    return pkg("app", app('[do.create(as_="t", body={"kind": "X"}), do.use(MakeAgentJob, title="T", practice="M", handle="job", link=About%s)]' % extra,
                          imports="from jobs import MakeAgentJob\nfrom base import About"), {"jobs": jobs}).tools["Go"].steps
st = made_here(', link_to="t"')
check("24 link_to: the job's body has no about, and its About link goes to the handle",
      [s.action for s in st] == ["create", "create", "link"] and "about" not in st[1].args["body"]
      and (st[2].args.get("frm"), st[2].args.get("to")) == ("job", "t"), [(s.action, s.args) for s in st])
a = pkg("app", app('[do.use(MakeAgentJob, title="T", about=arg.x, practice="M", handle="job", link=About)]',
                   imports="from jobs import MakeAgentJob\nfrom base import About"), {"jobs": jobs}).tools["Go"].steps
check("24a left out, link_to is about: the body's about and the link's target are the same arg",
      a[0].args["body"]["about"] == a[1].args.get("to"), [(s.action, s.args) for s in a])
sys.exit(failed > 0)

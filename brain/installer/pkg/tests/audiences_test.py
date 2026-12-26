"""python3 -m pkg.tests.audiences_test · audiences: one mapping in the Audiences package, each audience with the packages it gets,
the path a sign-in lands in it by and who runs it; what load and the compiler refuse, and what the release carries. Each audience
is a core Group, and a person is in it by the core's member link; the Members entry lists them to whoever runs one."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES
from pkg.disk import from_disk
from pkg.compiler import compile_package
from pkg.load import Refused

fails = []
def check(name, ok, why=""):
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)
    if not ok: fails.append(name)

TREE = from_disk(PACKAGES)

def compiled(folder, old, new):
    def f(d):
        x = TREE(d)
        if d == folder:
            src = x["package.py"].decode()
            assert old in src, old
            x = dict(x, **{"package.py": src.replace(old, new, 1).encode()})
        return x
    try: return compile_package(f, folder)
    except Refused as e: return str(e)

EMPTY = re.findall(r"audiences=\{(?:[^{}]|\{[^{}]*\})*\}", TREE("audiences")["package.py"].decode())[-1]   # the live mapping in Package(...), whatever it holds
def with_audiences(text):
    return compiled("audiences", EMPTY, "audiences=" + text)

MAP = '{"Meeting API": {"gets": ["Cards", "Documents"], "signup": "/meeting-api"}, "CRM users": {"gets": ["People"]}}'
parts = with_audiences(MAP)
check("a mapping compiles", isinstance(parts, dict), parts)
if isinstance(parts, dict):
    m = json.loads(parts["release.json"])["audiences"]
    check("the release carries each audience: name, record key, what it gets, its sign-up path, who runs it",
          m == [{"name": "Meeting API", "key": "group:audiences/meeting-api", "gets": ["Cards", "Documents"], "run_by": "operator",
                 "signup": "/meeting-api"},
                {"name": "CRM users", "key": "group:audiences/crm-users", "gets": ["People"], "run_by": "operator"}], m)
    seed = json.loads(parts["groups/meeting-api.json.seed.json"])
    check("each audience is a core Group, changed by the operator's group (who runs it), seen by no one else, filed nowhere",
          seed == {"key": "group:audiences/meeting-api", "order": 27, "change": ["@seed:operator:group"], "see": []}, seed)
    check("its body is a Group with the audience's name, nothing else",
          json.loads(parts["groups/meeting-api.json"]) == {"kind": "Group", "name": "Meeting API"}, parts["groups/meeting-api.json"])
    check("no Collection is made for an audience (one membership primitive: the core's member link)",
          not any(path.startswith("collections/") for path in parts), sorted(parts))
    release = json.loads(parts["release.json"])
    check("the Members entry: a members list, in the Audiences section",
          release["sidebar"] == [{"section": "Audiences", "entries": [{"label": "Members", "reads": "members", "icon": "person"}]}],
          release["sidebar"])
check("an audience that gets no package that exists is refused", "which is no package" in str(with_audiences(MAP.replace('"People"', '"Nope"'))))
check("two audiences with one sign-up path are refused",
      "a path of its own" in str(with_audiences('{"A": {"gets": ["Cards"], "signup": "/x"}, "B": {"gets": ["Cards"], "signup": "/x"}}')))
check("run_by is the operator today", "run_by is one of" in str(with_audiences('{"A": {"gets": ["Cards"], "run_by": "anyone"}}')))
check("an audience gets something", "gets lists" in str(with_audiences('{"A": {"gets": []}}')))
check("audiences are declared in the Audiences package only",
      "Package takes" not in str(compiled("documents", 'audience="everyone"', 'audience="everyone", audiences={}'))
      and "Audiences package only" in str(compiled("documents", 'audience="everyone"', 'audience="everyone", audiences={}')))
check('audience="everyone" in package.py reaches the release', json.loads(compile_package(TREE, "cards")["release.json"])["audience"] == "everyone")
check('audience is "everyone" or left out', "audience is one of" in str(compiled("cards", 'audience="everyone"', 'audience="some"')))
check("a members list belongs to the Audiences package only",
      "only the Audiences package lists" in str(compiled("people", "\npackage = Package(",
                                                         '\nclass Them(Entry):\n    label = "Them"\n    reads = "members"\n\n\npackage = Package(')))
sys.exit(1 if fails else 0)

"""python3 installer/pkg/tests/livecore_test.py · a hold on a core feature releases only when the brain the install writes to RUNS it:
its /healthz build contains the commit that brought the feature's marker into core/, read from git, never a code step (G1 and G3
changed no step) and never a literal. One line; exit 1 on any failure."""
import os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg import livecore as L, automations as A, install

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

G3 = A.G3
SCRATCH = tempfile.TemporaryDirectory()                    # a repository of the test's own: the core before the marker, then with it
def commit(text, message):
    path = os.path.join(SCRATCH.name, "core", *G3[0].split("/")); os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f: f.write(text)
    for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message]):
        subprocess.run(["git", "-C", SCRATCH.name] + args, check=True, capture_output=True)
subprocess.run(["git", "init", "-q", SCRATCH.name], check=True, capture_output=True)
commit("def check():\n    pass\n", "before")
commit("def check():\n    pass\n\n\n" + G3[1] + "scope):\n    pass\n", "the marker")
commit("def check():\n    return None\n\n\n" + G3[1] + "scope):\n    pass\n", "after")
check("0 this tree's core holds the marker", L.has_text(*G3))
L.REPO = SCRATCH.name
feature = L.commit_of(*G3)
rc, parent = L.git("rev-parse", feature + "^1") if feature else (1, "")
rc2, head = L.git("rev-parse", "HEAD")
check("1 the marker's commit is the first whose file holds it", feature and L.git("rev-parse", "HEAD^1")[1] == feature, feature)
check("1b the marker is in the core file at HEAD", G3[1] in L.git("show", "HEAD:./core/" + G3[0])[1])
L._TEXT[G3[0]] = G3[1]     # the checks below judge the live build; what this checkout has materialised (a pin older than G3) is no part of it

def at(build, fetch=None):
    L.LIVE.update(origin=None, build=None)
    L.use("https://brain.test", fetch=fetch or (lambda o: {"build": build}))
    return L.runs(*G3)
check("2 a brain built from HEAD runs it", at(head))
check("3 a brain built before it does not: held", rc == 0 and not at(parent))
check("4 a brain whose build this repository lacks: held (fail-closed)", not at("0123456789ab"))
check("5 a brain that does not answer: held", not at(None, fetch=lambda o: (_ for _ in ()).throw(OSError("down"))))
check("5b a brain that answers no build: held", not at(""))
L.LIVE.update(origin=None, build=None)
check("6 with no brain in use the pinned core's text decides, as before", L.runs(*G3) and not L.runs("api/automations.py", "def no_such_feature("))
L._TEXT[G3[0]] = "a pinned core from before G3"
check("6b a pinned core without the marker is never run, even on a brain built from HEAD", not at(head))
L._TEXT[G3[0]] = G3[1]
at("0123456789ab")
check("9 a build this clone lacks says so in the hold: git fetch origin", "git fetch origin" in L.note() and "0123456789ab" in L.note(), L.note())
at(head)
check("9b a build this clone has adds nothing", L.note() == "")
at("0123456789ab")
L.LIVE["origin"] = "https://brain.test"
held = A.held({"scope": {"account": "contacts"}})
check("9c the account-scope hold carries it", held and "git fetch origin" in held[0], held)
L._TEXT.clear()
check("7 a marker the core does not hold is never run, whatever the build", not (at(head) and L.runs("api/automations.py", "def no_such_feature(")))
import inspect
check("8 install reads the brain it writes to before it compiles", "livecore.use(origin)" in inspect.getsource(install.plan)
      and inspect.getsource(install.plan).index("livecore.use(origin)") < inspect.getsource(install.plan).index("compile_package(files_of"))
L.LIVE.update(origin=None, build=None)
print("livecore: %s" % ("all hold" if not failed else "%d FAILED" % failed))
sys.exit(failed > 0)

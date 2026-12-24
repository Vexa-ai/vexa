"""python3 installer/pkg/tests/brain_lock_test.py · the install lock shared beside other installs, alone as before.

The caller runs installs whose packages do not meet side by side (its own per-package locks). pkg's lock on the
brain is then taken shared (VEXA_INSTALL_BRAIN_LOCK=shared): shared holders run together, one taken alone waits for them and keeps
its place in the queue, and a plan that adds or removes a brain-wide name is refused before writing (the caller plans it again alone).
"""
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg import hot, install
from pkg.load import Refused

ROWS = []
def check(name, ok, detail=""):
    ROWS.append(ok); print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % str(detail)[:300]), flush=True)

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = tempfile.mkdtemp(prefix="brainlock-")
ORIGIN = "https://brain.example.test"


def holder(mode, hold_s, out):
    """a child that takes the lock in mode, holds it hold_s, and writes when it got it and let go"""
    code = ("import sys, time, json; sys.path.insert(0, %r); import where; from pkg import hot\n"
            "t0 = time.time()\n"
            "with hot.Lock(%r, 'test', wait=20, folder=%r, mode=%r):\n"
            "    got = time.time(); time.sleep(%r)\n"
            "open(%r, 'w').write(json.dumps({'got': got, 'left': time.time()}))\n") % (HERE, ORIGIN, FOLDER, mode, hold_s, out)
    return subprocess.Popen([sys.executable, "-c", code])


def times(path):
    return json.load(open(path))


os.environ.pop("VEXA_INSTALL_BRAIN_LOCK", None)
check("mode: alone unless the caller says shared", hot.brain_lock_mode() == "alone")
os.environ["VEXA_INSTALL_BRAIN_LOCK"] = "shared"
check("mode: shared when the caller says so", hot.brain_lock_mode() == "shared")
os.environ["VEXA_INSTALL_BRAIN_LOCK"] = "alone"
check("mode: alone when the caller says alone", hot.brain_lock_mode() == "alone")
os.environ.pop("VEXA_INSTALL_BRAIN_LOCK", None)

a, b = os.path.join(FOLDER, "a.json"), os.path.join(FOLDER, "b.json")
pa = holder("shared", 1.5, a); time.sleep(0.3); pb = holder("shared", 1.5, b); pa.wait(); pb.wait()
A, B = times(a), times(b)
check("shared: two shared installs hold it at once", B["got"] < A["left"], (A, B))

a, b, c = (os.path.join(FOLDER, x + "2.json") for x in "abc")
pa = holder("shared", 1.5, a); time.sleep(0.3)
pb = holder("alone", 0.2, b); time.sleep(0.3)
pc = holder("shared", 0.2, c)
for p in (pa, pb, pc):
    p.wait()
A, B, C = times(a), times(b), times(c)
check("alone: waits for the shared holder", B["got"] >= A["left"] - 0.05, (A, B))
check("alone: keeps its place: a shared one that came after waits for it", C["got"] >= B["left"] - 0.05, (B, C))

a, b = os.path.join(FOLDER, "a3.json"), os.path.join(FOLDER, "b3.json")
pa = holder("alone", 1.0, a); time.sleep(0.3); pb = holder("shared", 0.2, b); pa.wait(); pb.wait()
A, B = times(a), times(b)
check("shared: waits while one holds it alone", B["got"] >= A["left"] - 0.05, (A, B))

lock = hot.Lock(ORIGIN, "test", wait=5, folder=FOLDER, mode="shared")
with lock:
    pass
check("shared: a shared holder does not write itself into the lock file", open(lock.path).read() == "", open(lock.path).read())
q = lock.path + ".queue"
for name in ("%020d-%d-%d-x" % (time.time_ns(), int(time.time()) + 60, os.getpid()), "junk"):
    open(os.path.join(q, name), "w").write("x")
check("queue: a ticket of another shape is dropped, a shared one kept",
      hot.Lock(ORIGIN, "t", folder=FOLDER).__class__ and (lambda L: (setattr(L, "qdir", q), L.queue())[1])(hot.Lock(ORIGIN, "t", folder=FOLDER)) == [])
keep = "%020d-%d-%d-s" % (time.time_ns(), int(time.time()) + 60, os.getpid())
open(os.path.join(q, keep), "w").write("x")
L = hot.Lock(ORIGIN, "t", folder=FOLDER); L.qdir = q
check("queue: a live shared ticket stays in line", L.queue() == [keep], L.queue())
os.unlink(os.path.join(q, keep))


class Brain:
    """an installed Scratch at one release, its names and role"""
    def __init__(self, names, provides=None):
        self.body = {"package": "Scratch", "release": "Scratch@0.1.0", **({"provides": provides} if provides else {})}
        self.names = names
    def read(self, key):
        return {"id": "i", "rev": 1, "body": json.dumps(self.body)} if key == "installed:scratch" else None
    def release_meta(self, key):
        return {"package": "Scratch", "version": "0.1.0", "names": self.names, "uses": {}, "types": [], "links": []}


def refused(B, manifest):
    try:
        install.brain_wide_alone(B, manifest)
        return None
    except Refused as e:
        return str(e)


SAME = {"Type": ["ScratchNote"], "tool": ["scratch_add"]}
os.environ["VEXA_INSTALL_BRAIN_LOCK"] = "shared"
check("names: the same names, in another order, plan under a shared lock",
      refused(Brain(SAME), {"package": "Scratch", "names": {"tool": ["scratch_add"], "Type": ["ScratchNote"]}}) is None)
check("names: a new Type is refused with the words the caller reads",
      hot.BRAIN_WIDE in (refused(Brain(SAME), {"package": "Scratch", "names": dict(SAME, Type=["ScratchNote", "Draft"])}) or ""))
check("names: a removed tool is refused", refused(Brain(SAME), {"package": "Scratch", "names": {"Type": ["ScratchNote"]}}) is not None)
check("names: a new provides role is refused",
      refused(Brain(SAME), {"package": "Scratch", "names": SAME, "provides": ["view.catalog"]}) is not None)
check("names: a package providing a role is refused under shared even unchanged (pkg safe on its own)",
      refused(Brain(SAME, provides=["view.catalog"]), {"package": "Scratch", "names": SAME, "provides": ["view.catalog"]}) is not None)
check("names: a package not installed yet is refused (every name is new)",
      refused(type("Empty", (), {"read": lambda self, k: None})(), {"package": "Scratch", "names": SAME}) is not None)
NEW = {"package": "Scratch", "names": dict(SAME, Type=["ScratchNote", "Draft"])}
seen = []
early = hot.wide_early(Brain(SAME), lambda n: seen.append(n) or NEW, ["scratch"])
check("early: a new Type is refused before the batch reads the brain, with the words the caller reads",
      hot.BRAIN_WIDE in (early or "") and seen == ["scratch"], early)
check("early: the same names pass", hot.wide_early(Brain(SAME), lambda n: {"package": "Scratch", "names": SAME}, ["scratch"]) is None)
def boom(n):
    raise ValueError("will not compile here")
check("early: a package that will not compile is left to the full plan", hot.wide_early(Brain(SAME), boom, ["scratch"]) is None)
check("early: the second of two packages adding a name is found",
      hot.BRAIN_WIDE in (hot.wide_early(Brain(SAME), lambda n: NEW if n == "b" else {"package": "Scratch", "names": SAME}, ["a", "b"]) or ""))
seen = []
check("early: once the read phase is done, the rest is left to the full plan",
      hot.wide_early(Brain(SAME), lambda n: seen.append(n) or NEW, ["a", "b"], lambda: True) is None and seen == [])
os.environ.pop("VEXA_INSTALL_BRAIN_LOCK", None)
check("early: held alone, nothing is checked early", hot.wide_early(Brain(SAME), lambda n: NEW, ["scratch"]) is None)
check("names: held alone, nothing is refused here (check_names decides, as before)",
      refused(Brain(SAME), {"package": "Scratch", "names": dict(SAME, Type=["New"])}) is None)

print("%d of %d passed" % (sum(ROWS), len(ROWS)))
sys.exit(0 if all(ROWS) else 1)

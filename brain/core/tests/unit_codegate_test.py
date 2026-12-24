"""core/tests/unit_codegate_test.py · the code gate's one allowed use of signal, and what stays refused (15 Dec 2026). Runs the gate's own
scan (shared/checks/gates/codegate) over small files in a temporary folder laid out as the repository. Offline.

  python3 core/tests/unit_codegate_test.py"""
import os, sys, tempfile
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.dont_write_bytecode = True
_l = SourceFileLoader("codegate", os.path.join(ROOT, "shared", "checks", "gates", "codegate"))
G = module_from_spec(spec_from_loader("codegate", _l)); _l.exec_module(G)
OK, BAD = [0], []
TMP = tempfile.TemporaryDirectory(); G.ROOT = TMP.name
os.makedirs(os.path.join(TMP.name, "core", "api"))


def found(text, name="server.py"):
    p = os.path.join(TMP.name, "core", "api", name)
    with open(p, "w", encoding="utf-8") as f: f.write(text)
    return [w for _, w in G.scan(p, set())]


def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %r" % (name, got))


def red(name, text, where="server.py"):
    got = found(text, where); check(name, bool(got), got)


ONE = "def main():\n    import signal\n    def term(*a): pass\n    signal.signal(signal.SIGTERM, term)\n"
got = found(ONE); check("the one use in server.py passes", got == [], got)
got = found("import heapq\nheapq.heappush([], 1)\n", "worker.py"); check("heapq passes", got == [], got)
red("a second use", ONE + "    signal.signal(signal.SIGTERM, term)\n")
red("the same use in another file", ONE, "worker.py")
red("another signal", ONE.replace("SIGTERM", "SIGKILL"))
for x in ("signal.pthread_kill(1, 9)", "signal.raise_signal(9)", "signal.setitimer(0, 1)", "signal.alarm(1)", "k = signal", "print(signal)",
          "getattr(signal, 'pthread_kill')(1, 9)", "signal.signal(signal.SIGTERM, signal.SIG_IGN)"):
    red("beside the one use: " + x, ONE + "    " + x + "\n")
red("alone: pthread_kill", "import signal\nsignal.pthread_kill(1, 9)\n")
red("from signal import", "from signal import signal, SIGTERM\nsignal(SIGTERM, None)\n")
red("from signal import *", "from signal import *\n")
red("import signal as another name", "import signal as g\ng.pthread_kill(1, 9)\n")
red("a handler that is the module's own", ONE.replace(", term)", ", signal)"))
red("__dict__", "class A: pass\nA().__dict__\n")
red("os.kill", "import os\nos.kill(1, 9)\n")
print("codegate gate: %d ok, %d wrong" % (OK[0], len(BAD)))
for b in BAD: print("  WRONG", b)
sys.exit(1 if BAD else 0)

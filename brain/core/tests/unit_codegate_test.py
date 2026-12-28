"""core/tests/unit_codegate_test.py · the code gate's one allowed use of signal, and what stays refused. Runs the gate's own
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
for _d in ("server", "agent", "request"): os.makedirs(os.path.join(TMP.name, "core", "api", _d))


def found(text, name="server/app.py"):
    p = os.path.join(TMP.name, "core", "api", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(text)
    return [w for _, w in G.scan(p, G.names_for(p, G.own_modules()))]


def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %r" % (name, got))


def red(name, text, where="server/app.py"):
    got = found(text, where); check(name, bool(got), got)


ONE = "def main():\n    import signal\n    def term(*a): pass\n    signal.signal(signal.SIGTERM, term)\n"
got = found(ONE); check("the one use in server/app.py passes", got == [], got)
got = found("import heapq\nheapq.heappush([], 1)\n", "runs/worker.py"); check("heapq passes", got == [], got)
red("a second use", ONE + "    signal.signal(signal.SIGTERM, term)\n")
red("the same use in another file", ONE, "runs/worker.py")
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
# whose module may import whose
for x in ("request/tx.py", "agent/chat.py", "agent/__main__.py", "runs/__init__.py", "request/__init__.py", "agent/__init__.py", "server/other.py"): found("", x)
got = found("from core.api.request import tx\nimport core.api.request.tx\n"); check("a folder's module by its full name passes", got == [], got)
got = found("from core.api.agent import chat\nfrom core.api.request import tx\n", "agent/__main__.py"); check("the agent's start file imports the core", got == [], got)
red("the core imports the agent", "from core.api.agent import chat\n")
got = found("from core.api.agent import answers, model_loop\n"); check("the core imports what it shares with the agent", got == [], got)
red("the core imports the agent's folder", "from core.api import agent\n")
red("the agent's other files import the core", "from core.api.request import tx\n", "agent/chat.py")
red("a module by its short name", "import tx\n")
red("a relative import", "from . import other\n")
red("the package above the core", "from core import api\n")
# one way into a transaction
red("naming the caller outside the way in", "def f(c): c.execute(\"SELECT set_config('core.caller', %s, true)\", (1,))\n", "records/batch.py")
red("a slot outside the way in", "from core.api.request import postgres\nwith postgres.Slot() as c: pass\n", "records/batch.py")
red("the pool outside the way in", "from core.api.request import postgres\nwith postgres.pool.connection() as c: pass\n", "records/batch.py")
got = found("from core.api.request import postgres\ndef shared():\n    with postgres.Slot() as c: c.execute(\"SELECT set_config('core.caller', '', true)\")\n", "request/transaction.py")
check("the way in itself passes", got == [], got)
for x in ("urllib.request.urlopen('u')", "urllib.request.build_opener()", "socket.create_connection(('h', 1))", "socket.getaddrinfo('h', 1)", "http.client.HTTPSConnection('h')", "psycopg.connect('d')"):
    m = "import urllib.request\nimport socket\nimport http.client\nimport psycopg\n"
    red("a connection past the ports: " + x, m + x + "\n", "records/batch.py")
    got = found(m + x + "\n", "server/outside.py"); check("...and the real side opens it: " + x, got == [], got)
ACTS = "def tx(who):\n    class T:\n        def __enter__(s): s.c.execute(\"SELECT core_act(%s::jsonb)\", (who,))\n    return T()\n"
got = found(ACTS, "request/transaction.py"); check("saying who acts, once, in the way in passes", got == [], got)
red("saying it twice", ACTS.replace("(who,))", "(who,)); s.c.execute(\"SELECT core_act(%s::jsonb)\", (who,))"), "request/transaction.py")
red("saying it elsewhere", "def f(c): c.execute(\"SELECT core_act(%s::jsonb)\", (1,))\n", "records/batch.py")
for x in ("elevated", "class", "broker", "bounded", "cause", "session", "acting"):
    red("a mark of its own beside it: core." + x, ACTS + "def g(c): c.execute(\"SELECT set_config('core.%s', '1', true)\")\n" % x, "request/transaction.py")
print("codegate gate: %d ok, %d wrong" % (OK[0], len(BAD)))
for b in BAD: print("  WRONG", b)
sys.exit(1 if BAD else 0)

"""leave_test.py · term-exit v2: brain-api's own server, H and stoppable() in a real child process on a free port, ended by SIGTERM while
requests are in it. No database: route() is the child's for /slow, the real flow.stream (its reads faked) for /poll.
Needs psycopg, psycopg_pool and cryptography, like server.py. python core/api/leave_test.py"""
import http.client, json, os, signal, subprocess, sys, threading, time

API = os.path.dirname(os.path.abspath(__file__))
CHILD = """
import contextlib, os, sys, threading, time
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.join(sys.argv[1], "..", "tests"))
import server as S, listen_standin
S.worker.S, S.worker.LEAVE_S = S, float(sys.argv[2])
S.listen = listen_standin.standin()
S.flow._events = lambda *a: []
S.flow._seal = lambda c: "CUR"
class Cn:
    def execute(s, *a): return s
    def fetchone(s): import datetime; return ("1", datetime.datetime(2026, 1, 1))
@contextlib.contextmanager
def tx(*a, **k): yield Cn()
S.tx = tx
def route(s, m):
    p = s.path
    if p.startswith("/slow"): time.sleep(float(p.split("=")[1])); return s.send(200, {"slow": True})
    if p == "/poll": return s.send(200, S.flow.stream("me", {"wait": ["20"]}))
    if p == "/feed": S.unheld(s); time.sleep(60)
    s.send(200, {"ok": True})
S.H.route = route
S.stoppable()
srv = S.Server(("127.0.0.1", 0), S.H); print("PORT", srv.server_address[1], flush=True)
srv.serve_forever()
"""
ok, bad = [0], []
def check(name, cond, got=None):
    if cond: ok[0] += 1
    else: bad.append(name); print("WRONG", name, got)

def run(paths, leave_s=8.0, late=None, twice=False):
    """send each path, SIGTERM 0.5 s later; -> (exit code, seconds to exit, {path: (status, body, seconds after SIGTERM) or the error}, output)"""
    p = subprocess.Popen([sys.executable, "-c", CHILD, API, str(leave_s)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = head = ""
    while not line.startswith("PORT"):
        line = p.stdout.readline(); head += line
        if not line: raise SystemExit("the child did not start:\n" + head)
    port, got, at = int(line.split()[1]), {}, [None]
    def ask(path):
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30); c.request("GET", path); r = c.getresponse()
            got[path] = (r.status, json.loads(r.read()), time.monotonic() - (at[0] or time.monotonic()))
        except Exception as e: got[path] = type(e).__name__
    ts = [threading.Thread(target=ask, args=(x,), daemon=True) for x in paths]
    for t in ts: t.start()
    time.sleep(0.5); at[0] = time.monotonic(); p.send_signal(signal.SIGTERM)
    if twice: time.sleep(0.2); p.send_signal(signal.SIGTERM)
    if late: time.sleep(0.5); ask(late)
    try: out, _ = p.communicate(timeout=20)
    except subprocess.TimeoutExpired: p.kill(); out, _ = p.communicate()
    dt = time.monotonic() - at[0]
    for t in ts: t.join(5)
    return p.returncode, dt, got, out

rc, dt, got, out = run([])
check("idle: the process ends by itself at once, code 0", rc == 0 and dt < 2, (rc, dt, out))
rc, dt, got, out = run(["/slow=2"], late="/now", twice=True)
check("a request being answered gets its whole answer, then the process ends (two SIGTERMs)", got["/slow=2"][:2] == (200, {"slow": True}) and rc == 0 and 1.4 < dt < 4, (rc, dt, got, out))
check("a request that arrives while it is leaving is answered", got["/now"][:2] == (200, {"ok": True}), got)
rc, dt, got, out = run(["/poll"])
check("a stream's wait is answered at once: no events, the cursor", got["/poll"][:2] == (200, {"events": [], "cursor": "CUR"}) and got["/poll"][2] < 2.5 and rc == 0 and dt < 4, (rc, dt, got, out))
rc, dt, got, out = run(["/slow=20"], leave_s=1.5)
check("a request longer than LEAVE_S does not hold the process", rc == 0 and 1.4 < dt < 4 and isinstance(got["/slow=20"], str), (rc, dt, got, out))
rc, dt, got, out = run(["/feed"])
check("an answer open for minutes (unheld) is not waited for", rc == 0 and dt < 2, (rc, dt, got, out))
print("leave: %d ok, %d wrong" % (ok[0], len(bad))); sys.exit(1 if bad else 0)

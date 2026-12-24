"""shared/deploy/proofs/test/worker_identity_stand_test.py · W3 (the worker's own identity) on a stand of your own, never the shared one:
  3   the operator's source-worker fact is refused 403 through the API; a signed statement naming the worker is refused 401 at caller()
  7   a stand from migrate's stand branch (BOOTSTRAP_FIXTURE=1) gets the worker's identity: core_worker() set, core_worker_check() 0
      (the load.sh path and the fixture's CHECKSUM are core/tests/63_worker_id.py's)
  11  one worker at a time, one session per process: two processes with their listeners down, alone() in each
Settings, each required (no default): BRAIN_API, BRAIN_OPERATOR, BRAIN_SIGNER_KEY (a running brain-api with W3's code); WORKER_EMPTY_DSN
(an empty database on your own Postgres, as its superuser: migrate installs there); WORKER_LOCK_APP_DSN (core_app on a database with
W3's core and no brain-api attached: a running listener would hold the lock) and WORKER_LOCK_SU_DSN (its superuser, for the backend list
and pg_terminate_backend).

  python3 shared/deploy/proofs/test/worker_identity_stand_test.py"""
import json, os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))

if len(sys.argv) > 1 and sys.argv[1] == "--child":                # one process: a listener kept down, alone() on command
    import listen
    L = listen.Listener(sys.argv[2]); L.up = False
    def say(**k): print(json.dumps(k), flush=True)
    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "alone": got = L.alone(); say(held=got, pid=(L.conn.info.backend_pid if L.conn is not None and not L.conn.closed else None))
        elif cmd == "listen": L.start(); time.sleep(1.5); say(up=L.up, held=L.leader, pid=(L.conn.info.backend_pid if L.conn is not None else None))
        elif cmd == "quit": break
    sys.exit(0)

need = {k: os.environ.get(k) for k in ("BRAIN_API", "BRAIN_OPERATOR", "BRAIN_SIGNER_KEY", "WORKER_EMPTY_DSN", "WORKER_LOCK_APP_DSN", "WORKER_LOCK_SU_DSN")}
missing = [k for k, v in need.items() if not v]
if missing: sys.exit("set %s to your own stand (no default)" % ", ".join(missing))
import psycopg
from client import Checks, call, token
import seedkeys as _sk; _sk.OPERATOR = os.environ.get("BRAIN_OPERATOR") or _sk.OPERATOR   # the operator this client acts for (brain-api reads it from the database)
from seedkeys import key_id
C = Checks(); OP = need["BRAIN_OPERATOR"]; WK = key_id(OP, "core:worker")

# ---- 3: the API refuses the operator a worker record, and caller() refuses a statement naming the worker ------------------------
st, n = call("POST", "/v1/node", {"body": {"kind": "Note", "name": "w3 test 3"}}, tok=token(OP))
nid = (n or {}).get("id")
fs, fb = call("POST", "/v1/fact", {"node": nid, "body": {"op": "run"}, "source": "worker"}, tok=token(OP)) if nid else (0, None)
C.add("3 the operator writing a source-worker fact through the API is refused 403", fs == 403, (st, fs, fb))
ws, wb = call("GET", "/v1/whoami", tok=token(WK))
C.add("3 a signed statement naming the worker's id is refused 401 at caller(), as a sealed identity's is", ws == 401, (ws, wb))

# ---- 7: migrate's stand branch makes the worker's identity ------------------------------------------------------------------------
mig = open(os.path.join(ROOT, "shared", "deploy", "run", "migrate")).read().replace("$(cat shared/deploy/SQL_SHA)", "test")   # as stand-seed/test_bootstrap.py does
r = subprocess.run(["docker", "run", "--rm", "--network", "host", "-v", ROOT + ":/app:ro", "-e", "MIGRATE_DSN=" + need["WORKER_EMPTY_DSN"],
                    "-e", "BOOTSTRAP_FIXTURE=1", "postgres:16", "bash", "-c", mig], capture_output=True, text=True)
C.add("7 migrate's stand branch installs and loads the fixture", r.returncode == 0, (r.stdout + r.stderr)[-600:])
with psycopg.connect(need["WORKER_EMPTY_DSN"], autocommit=True) as c:
    op7 = c.execute("SELECT core_operator()::text").fetchone()[0]
    c.execute("SELECT set_config('core.caller', %s, false)", (op7,))
    want = c.execute("SELECT core_key_id('core:worker')::text").fetchone()[0]
    got, chk = c.execute("SELECT core_worker()::text, core_worker_check()").fetchone()
C.add("7 migrate's stand branch: core_worker() is the fixture root's key core:worker, the check 0", got == want and chk == 0, (got, want, chk))

# ---- 11: one worker at a time, one session per process ---------------------------------------------------------------------------
def child():
    return subprocess.Popen([sys.executable, os.path.abspath(__file__), "--child", need["WORKER_LOCK_APP_DSN"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def ask(p, cmd): p.stdin.write(cmd + "\n"); p.stdin.flush(); return json.loads(p.stdout.readline())
def bye(p): p.stdin.write("quit\n"); p.stdin.flush(); p.wait()    # the child answers quit with no line
su = psycopg.connect(need["WORKER_LOCK_SU_DSN"], autocommit=True)
sessions = lambda pid: su.execute("SELECT count(*) FROM pg_stat_activity WHERE pid = %s", (pid,)).fetchone()[0] if pid else 0
listeners = lambda: su.execute("SELECT count(*) FROM pg_stat_activity WHERE application_name = 'brain-api listener'").fetchone()[0]
if listeners(): sys.exit("11: a listener is already on WORKER_LOCK_APP_DSN's database; it would hold the lock (use one no brain-api uses)")
p1, p2 = child(), child()
a1, a2 = ask(p1, "alone"), ask(p2, "alone")
C.add("11 both listeners down: alone() starts each process's one listener session; exactly one gets the lock", [a1["held"], a2["held"]].count(True) == 1 and a1["pid"] and a2["pid"], (a1, a2))
H, O = (p1, p2) if a1["held"] else (p2, p1); hpid = (a1 if a1["held"] else a2)["pid"]
C.add("11 the two processes hold two sessions in all, one each", listeners() == 2, listeners())
again = ask(H, "alone")
C.add("11 the holder keeps the lock on that same session", again["held"] and again["pid"] == hpid, again)
up = ask(H, "listen")
C.add("11 the holder's listener comes back on that same session, the lock kept, no second session",
      up["up"] and up["held"] and up["pid"] == hpid and listeners() == 2, (up, listeners()))
oup = ask(O, "listen"); o2 = ask(O, "alone")
C.add("11 the other process's listener comes up and still stands by", oup["up"] and not oup["held"] and not o2["held"], (oup, o2))
H.kill(); H.wait(); time.sleep(6.0)                               # SCHEMA_S (5 s) plus a tick: the other's listener asks the lock again
o3 = ask(O, "alone")
C.add("11 kill the holder: the other gets the lock within one schema read", o3["held"], o3)
bye(O)
p3, p4 = child(), child(); b3, b4 = ask(p3, "alone"), ask(p4, "alone")
HH, OO = (p3, p4) if b3["held"] else (p4, p3); hp = (b3 if b3["held"] else b4)["pid"]
su.execute("SELECT pg_terminate_backend(%s)", (hp,)); time.sleep(0.5)
gone = ask(HH, "alone")
C.add("11 a server-ended session: the lock and the listening go together; alone() answers not held at once", not gone["held"] and sessions(hp) == 0, gone)
oo = ask(OO, "alone"); hh = ask(HH, "alone")
C.add("11 ...then one of the two gets the lock again on a new session, never both", [oo["held"], hh["held"]].count(True) == 1 and (not hh["held"] or hh["pid"] != hp), (oo, hh))
for p in (HH, OO): bye(p)
su.close()

C.done("worker identity stand")

"""Shared by every test in core/tests. Not core code: no rule and no schema lives here.
A test connects as core_app for every act under test, and as the stand's superuser only for setup and independent comparison."""
import json, os, subprocess, sys, threading, time, datetime, hashlib
import psycopg
from harness import connect, Checks, pct, dsn

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ALL = "00000000-0000-0000-0000-000000000001"
APP_PW = "spike"                       # the stand's password for core_app (set by fresh_db)
MEMBER, SEE, CHANGE, IN = 1, 2, 3, 5

def fid(n):
    """The deterministic test id for counter n: the uuidv7 layout with a fixed base time. Same formula as fx.id() in the fixtures:
    48 bits = 1,700,000,000,000 ms + n; version 7; the rest from md5(n) with the variant bits set."""
    h = hashlib.md5(str(n).encode()).hexdigest()
    x = "%012x7%s8%s" % (1700000000000 + n, h[13:16], h[17:32])
    return "%s-%s-%s-%s-%s" % (x[:8], x[8:12], x[12:16], x[16:20], x[20:])      # the form Postgres prints

def fresh_db(name):
    """drop, create, load the tables and functions, no first records. Returns (owner connection, application connection)."""
    adm = connect("spike"); adm.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % name); adm.execute("CREATE DATABASE %s" % name); adm.close()
    r = subprocess.run([os.path.join(REPO, "core", "sql", "create-database.sh"), "--tables", name], capture_output=True, text=True)   # fixtures bring "all" and its admin
    if r.returncode: raise RuntimeError("install failed: " + r.stdout + r.stderr)
    su = connect(name); su.execute("ALTER ROLE core_app PASSWORD '%s'" % APP_PW)
    su.execute("INSERT INTO core_setting (key, value) VALUES ('fills_on', 'true')")   # the tests drive the fills; fills_held tests them off
    return su, app_conn(name)

def app_conn(db): return connect(db, "core_app", APP_PW)


def bootstrap(db, email):
    """core/sql/first-operator.sql on a fresh install, naming the first operator by its address. -> the operator id it made"""
    from harness import psql
    import re
    out = psql("BEGIN;\n" + open(os.path.join(REPO, "core", "sql", "first-operator.sql")).read() + "\nCOMMIT;", db=db, vars={"email": email})
    return re.search(r"^operator ([0-9a-f-]{36})$", out, re.M).group(1)

def fixture(name, db, *kv):
    """load a fixture through shared/stand/fixture.sh (it verifies the recorded checksum). Returns its report line."""
    r = subprocess.run([os.environ["FIXTURE"], "load", name, db] + list(kv), capture_output=True, text=True)
    print(r.stdout.strip(), flush=True)
    if r.returncode: raise RuntimeError("fixture %s failed: %s %s" % (name, r.stdout, r.stderr))
    return r.stdout.strip().split("\n")[-1]

ELEVATE = False   # True in a test that acts as members stepped up (brain-api's core.elevated for a fresh sign-in session)


class As:
    """one transaction with the caller set the way the API sets it (transaction-local); with lib.ELEVATE, also core.elevated naming
    the caller, the way brain-api marks a session that stepped up (core/api/server.py tx)"""
    def __init__(s, c, caller, iso=None): s.c, s.caller, s.iso = c, caller, iso
    def __enter__(s):
        s.t = s.c.transaction(); s.t.__enter__()
        if s.iso: s.c.execute("SET TRANSACTION ISOLATION LEVEL " + s.iso)
        if s.caller is not None: s.c.execute("SELECT set_config('core.caller', %s, true)", (str(s.caller),))
        if s.caller is not None and ELEVATE: s.c.execute("SELECT set_config('core.elevated', %s, true)", (str(s.caller),))
        return s.c
    def __exit__(s, *a): return s.t.__exit__(*a)

class World:
    """a database plus helpers to act in it as a caller"""
    def __init__(w, db, su=None, app=None):
        w.db = db
        if su is None: su, app = fresh_db(db)
        w.su, w.app = su, app or app_conn(db)
    def run(w, caller, sql, params=None, c=None, iso=None):
        """rows for a statement that returns rows, else the row count. Raises on a refusal."""
        with As(c or w.app, caller, iso) as x:
            cur = x.execute(sql, params)
            return cur.fetchall() if cur.description else cur.rowcount
    def run_owner(w, caller, sql, params=None):
        """SETUP ONLY: a statement as core_owner with the caller set (the core's own role, which may write the core's own state)"""
        with As(w.su, caller) as x:
            x.execute("SET LOCAL ROLE core_owner"); cur = x.execute(sql, params)
            return cur.fetchall() if cur.description else cur.rowcount
    def act(w, caller, sql, params=None, c=None):
        """-> 'done' | 'no row' | 'refused: ...' for a write; 'seen' | 'nothing' for a read"""
        try:
            with As(c or w.app, caller) as x:
                cur = x.execute(sql, params)
                if cur.description: return "seen" if cur.fetchall() else "nothing"
                return "done" if cur.rowcount else "no row"
        except psycopg.Error as e:
            return "refused: " + str(e).split("\n")[0][:110]
    def must(w, caller, sql, params=None):
        r = w.act(caller, sql, params)
        if r != "done": raise RuntimeError("setup step failed: %s %s -> %s" % (sql, params, r))
    def session(w, caller):
        """a new application connection with the caller set for the whole session (for long runs of single statements)"""
        c = app_conn(w.db); c.execute("SELECT set_config('core.caller', %s, false)", (str(caller),)); return c
    def may(w, caller, node, kind=SEE):
        """may the caller see (or change) the record now"""
        return w.run(caller, "SELECT %s(%%s)" % ("core_may_change" if kind == CHANGE else "core_may_see"), (node,))[0][0]
    def one(w, sql, p=None): return w.su.execute(sql, p).fetchone()[0]
    def rows(w, sql, p=None): return w.su.execute(sql, p).fetchall()
    def person(w, n, body=None):
        """a person creates their own node, at their own id: the one id core_app may name (core_node_self)"""
        w.run(fid(n), "SELECT core_node_self(%s)", (body or "person %d" % n,)); return fid(n)
    def mk(w, caller, sql, params=None):
        """SETUP ONLY: a node insert at a test-chosen id, as the owner with the caller set (the caller still becomes the creator:
        the database reads core.caller to give a new node its creator). core_app may not name ids; access/hostile.py proves that
        refusal as core_app."""
        with As(w.su, caller) as x: x.execute(sql, params)
    def node(w, caller, n, body="n"):
        w.mk(caller, "INSERT INTO node (id, body) VALUES (%s, %s)", (fid(n), body)); return fid(n)
    def link(w, caller, s, d, k, until=None):
        w.must(caller, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, %s)", (s, d, k, until))
    def unlink(w, caller, s, d, k): w.must(caller, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k))
    def join(w, owner, person, group):
        """TEST-DATA STAND-IN, not how a person joins a group (that is core/sql/access/joining.sql): a member link needs change on
        both ends, and nobody holds both on a person and a group. Here the group's owner lends the person `change` on the group,
        the person adds the link, the owner takes the loan back."""
        w.must(owner, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, NULL)", (person, group))
        w.link(person, person, group, MEMBER)
        w.unlink(owner, person, group, CHANGE)
    def race(w, jobs):
        """jobs: (caller, sql, params). Run them at the same moment on separate connections. Returns 'ok', 'no row' or the error per job."""
        conns = [app_conn(w.db) for _ in jobs]; out = [None] * len(jobs); bar = threading.Barrier(len(jobs))
        def f(i):
            bar.wait()
            try:
                r = w.run(jobs[i][0], jobs[i][1], jobs[i][2], c=conns[i]); out[i] = "ok" if r else "no row"
            except psycopg.Error as e: out[i] = str(e).split("\n")[0]
        ts = [threading.Thread(target=f, args=(i,)) for i in range(len(jobs))]
        [t.start() for t in ts]; [t.join() for t in ts]; [c.close() for c in conns]
        return out
    def blocked_then(w, first, second):
        """first (caller, sql, params) runs and stays open; second starts and must wait; first commits. -> (second waited?, second's outcome)"""
        a, b = app_conn(w.db), app_conn(w.db); res = {}
        a.execute("BEGIN"); a.execute("SELECT set_config('core.caller', %s, true)", (str(first[0]),)); a.execute(first[1], first[2])
        def f():
            try:
                r = w.run(second[0], second[1], second[2], c=b); res["r"] = "ok" if r else "no row"
            except psycopg.Error as e: res["r"] = str(e).split("\n")[0]
        t = threading.Thread(target=f); t.start(); time.sleep(0.4); waited = t.is_alive()
        a.execute("COMMIT"); t.join(); a.close(); b.close()
        return waited, res["r"]

ok_ = lambda r: r == "done"
no_ = lambda r: r.startswith("refused") or r == "no row"

def closure_truth(su):
    """Independent of the database's closure code: path counts per kind, computed here from the links alone.
    -> {(kind, node, anc): paths}. Depth-first with memo; the links of one kind have no cycle."""
    out = {}
    for kind in (MEMBER, IN):
        up = {}
        for s, d in su.execute("SELECT src::text, dst::text FROM link WHERE kind = %s", (kind,)).fetchall(): up.setdefault(s, []).append(d)
        memo = {}
        def anc(n):
            if n in memo: return memo[n]
            memo[n] = None                      # marks "in progress": reaching it again would be a cycle
            acc = {}
            for m in up.get(n, ()):
                acc[m] = acc.get(m, 0) + 1
                sub = anc(m)
                if sub is None: raise RuntimeError("cycle in links of kind %d at %s" % (kind, m))
                for a, k in sub.items(): acc[a] = acc.get(a, 0) + k
            memo[n] = acc; return acc
        sys.setrecursionlimit(100000)
        for n in list(up):
            for a, k in anc(n).items(): out[(kind, n, a)] = k
    return out

def closure_stored(su):
    return {(k, n, a): p for k, n, a, p in su.execute("SELECT kind, node::text, anc::text, paths FROM closure").fetchall()}

def unruly(su):
    """nodes with no lasting change link; every node must keep one, so this must be 0"""
    return su.execute("SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM link l WHERE l.dst = n.id AND l.kind = 3 AND l.until IS NULL)").fetchone()[0]

def proves(C, tag, su):
    """what a loaded data set must satisfy, whoever loaded it: every write rule, closure, and a whole record"""
    one = lambda q, p=None: su.execute(q, p).fetchone()[0]
    C.add(tag + ": no node without a lasting change link", unruly(su) == 0)
    C.add(tag + ": closure has 0 differences (with path counts) and equals the independent walk", one("SELECT core_closure_check()") == 0 and closure_truth(su) == closure_stored(su),
          "%d closure rows" % one("SELECT count(*) FROM closure"))
    t = time.time(); d = one("SELECT count(*) FROM link_replay_diff")
    C.add(tag + ": the record is whole: replaying the facts gives the link table exactly", d == 0, "%d differences over %d links, %.1f s" % (d, one("SELECT count(*) FROM link"), time.time() - t))
    C.add(tag + ": every node has its create record", one("SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create')") == 0)
    C.add(tag + ": no loan from the loading stand-in is left behind (no change link with a near end time)",
          one("SELECT count(*) FROM link WHERE kind = 3 AND until IS NOT NULL AND until < now() + interval '2 hours'") == 0)
    C.add(tag + ": no member or in link has an end time; no group holds change on itself",
          one("SELECT count(*) FROM link WHERE kind IN (1, 5) AND until IS NOT NULL") == 0 and
          one("SELECT count(*) FROM link l WHERE l.kind = 3 AND l.src = l.dst AND EXISTS (SELECT 1 FROM link m WHERE m.dst = l.dst AND m.kind = 1)") == 0)
    C.add(tag + ": every group sees itself, and every member lets a group they are in see their person node",
          one("SELECT count(*) FROM (SELECT DISTINCT dst FROM link WHERE kind = 1) g WHERE NOT EXISTS (SELECT 1 FROM link s WHERE s.src = g.dst AND s.dst = g.dst AND s.kind = 2)") == 0 and
          one("""SELECT count(*) FROM link m JOIN node n ON n.id = m.src AND n.body NOT LIKE 'team %%' AND n.body NOT LIKE 'department%%' AND n.body NOT LIKE 'admins%%'
                 WHERE m.kind = 1 AND NOT EXISTS (SELECT 1 FROM link s WHERE s.src = m.dst AND s.dst = m.src AND s.kind = 2)""") == 0)


def finish(name, C, headline, numbers=None, conditions=""):
    """write $RESULTS/check-<name>.json and print one line. Exit code 0 only if every check holds."""
    out = dict(test=name, **{"pass": C.ok}, headline=headline, checks_passed=sum(1 for r in C.rows if r["ok"]), checks_total=len(C.rows),
               at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), stand=os.environ.get("STAND_LIMITS", ""),
               conditions=conditions, numbers=numbers or {}, checks=C.rows)
    with open(os.path.join(os.environ["RESULTS"], "check-%s.json" % name), "w") as f: json.dump(out, f, indent=1, default=str)
    print(json.dumps(dict(test=name, **{"pass": C.ok}, checks="%d/%d" % (out["checks_passed"], out["checks_total"]), headline=headline)), flush=True)
    sys.exit(0 if C.ok else 1)

"""Shared by every test in core/tests. Not core code: no rule and no schema lives here.
A test connects as core_app for every act under test, and as the stand's superuser only for setup and independent comparison."""
import json, os, subprocess, sys, threading, time, datetime, hashlib
import psycopg
from harness import connect, Checks, pct, dsn

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ALL = "00000000-0000-0000-0000-000000000001"
APP_PW = "spike"                       # the password for core_app (set by fresh_db, or by core/tests/run in its template)
MEMBER, SEE, CHANGE, IN = 1, 2, 3, 5

def fid(n):
    """The deterministic test id for counter n: the uuidv7 layout with a fixed base time. Same formula as fx.id() in the fixtures:
    48 bits = 1,700,000,000,000 ms + n; version 7; the rest from md5(n) with the variant bits set."""
    h = hashlib.md5(str(n).encode()).hexdigest()
    x = "%012x7%s8%s" % (1700000000000 + n, h[13:16], h[17:32])
    return "%s-%s-%s-%s-%s" % (x[:8], x[8:12], x[12:16], x[16:20], x[20:])      # the form Postgres prints

TAG = os.environ.get("RUN_TAG", "")     # core/tests/run gives each file its own, so files side by side never meet on a database name
def real(name):
    return name + TAG if TAG and name and "/" not in name and name not in ("spike", "postgres") and not name.endswith(TAG) else name   # a path (a fixture's out file) is no database
if TAG:                                  # every name a test gives, through any connection or psql, reaches its own copy
    import harness
    _dsn, _psql = harness.dsn, harness.psql
    harness.dsn = lambda db=None, user=None, password=None: _dsn(real(db), user, password)
    harness.psql = lambda sql=None, db="spike", file=None, vars=None: _psql(sql, real(db), file, vars)
    dsn = harness.dsn                    # the name the tests import from here, too

def fresh_db(name):
    """drop, create with the tables and functions, no first records. Returns (owner connection, application connection).
    Under core/tests/run a copy of its template (the schema loaded once, about 0.1 s); alone, the schema loaded here."""
    adm = connect("spike"); adm.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % real(name))
    tpl = os.environ.get("CORE_TEMPLATE")
    adm.execute("CREATE DATABASE %s" % real(name) + (" TEMPLATE %s" % tpl if tpl else "")); adm.close()
    if not tpl:
        r = subprocess.run([os.path.join(REPO, "core", "sql", "create-database.sh"), "--tables", real(name)], capture_output=True, text=True)   # fixtures bring "all" and its admin
        if r.returncode: raise RuntimeError("install failed: " + r.stdout + r.stderr)
    su = connect(name)
    if not tpl:
        su.execute("ALTER ROLE core_app PASSWORD '%s'" % APP_PW)
    return su, app_conn(name)

def app_conn(db): return connect(db, "core_app", APP_PW)


def bootstrap(db, email):
    """core/sql/first-operator.sql on a fresh install, naming the first operator by its address. -> the operator id it made"""
    from harness import psql
    import re
    out = psql("BEGIN;\n" + open(os.path.join(REPO, "core", "sql", "first-operator.sql")).read() + "\nCOMMIT;", db=db, vars={"email": email})
    return re.search(r"^operator ([0-9a-f-]{36})$", out, re.M).group(1)

def fixture(name, db, *kv):
    """load a fixture through core/tests/fixture.sh (it verifies the recorded checksum). Returns its report line."""
    r = subprocess.run([os.environ["FIXTURE"], "load", name, real(db)] + list(kv), capture_output=True, text=True)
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
        t = threading.Thread(target=f); t.start(); waited = False; until = time.time() + 10
        while t.is_alive() and time.time() < until and not waited:       # a state, not a time: the second waits on a lock
            waited = bool(w.su.execute("SELECT 1 FROM pg_stat_activity WHERE pid = %s AND wait_event_type = 'Lock'", (b.info.backend_pid,)).fetchone())
            if not waited: time.sleep(0.01)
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


# ---- packages: a brain with «all», an operator and three people, and a release as a package writes it (tests/packages)

J = lambda o: json.dumps(o, sort_keys=True)
EVERYONE = [{"kind": "see", "holder": ALL}]
ALL_CHANGES = ["new", "changed", "gone", "gains", "loses"]


class Brain:
    def __init__(self, name):
        self.w = w = World(name)
        w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
        self.op = w.person(9901, J({"kind": "Person", "name": "operator"}))
        w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (self.op,))
        self.ann, self.bob, self.cat = (w.person(9902 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("ann", "bob", "cat")))

    def apply(self, releases, me=None, look=False, digest=None, only=ALL_CHANGES, at=ALL):
        """the answer of core_apply, or the refusal as ('refused', sqlstate, its words)"""
        try:
            return self.w.run(me or self.op, "SELECT core_apply(%s::json, looked_at => %s, only_try => %s, only_these => %s, at => %s)",
                              (J(releases), digest, look, None if look or digest else only, at))[0][0]
        except psycopg.Error as e:
            return ("refused", e.sqlstate, e.diag.message_primary)

    def look_then_apply(self, releases, me=None, at=ALL):
        a = self.apply(releases, me, look=True, at=at)
        return a if refused(a) else self.apply(releases, me, digest=a["digest"], at=at)

    def id(self, key, space=None): return self.w.one("SELECT core_apply_id(%s, %s, %s)", (self.op, space, key))
    def has(self, key, space=None): return self.w.one("SELECT EXISTS (SELECT 1 FROM node WHERE id = core_apply_id(%s, %s, %s))", (self.op, space, key))
    def new(self, me, body): return str(self.w.run(me, "SELECT core_node_new(%s)", (J(body),))[0][0])
    def put_in(self, me, node, place): return self.w.act(me, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (node, place))
    def sees(self, me, node): return self.w.run(me, "SELECT core_may_see(%s)", (node,))[0][0]
    def tools(self, me): return sorted(json.loads(b)["name"] for _, b, *_ in self.w.run(me, "SELECT * FROM core_tools_offered()"))
    def declared(self, me): return {k: v for k, _, _, v in self.w.run(me, "SELECT * FROM core_declarations()")}


def refused(a): return isinstance(a, tuple) and a[0] == "refused"
def went(a): return isinstance(a, dict) and not a.get("in_the_way")


def release(name, ver="1.0.0", kind="Signal", field="line", tool=True, decl=None, extra=(), scope="all", fields=None, seen_by=ALL):
    """one package's release: its Setup, a Kind that refuses a record without `field` (or with any field not in `fields`), a tool,
    a declaration if asked; everyone at `seen_by` sees its records"""
    seen = [{"kind": "see", "holder": seen_by}]; low = name.lower(); major, minor, patch = (int(x) for x in ver.split("."))
    st = "setup:%s/%s" % (low, ver); inside = [{"kind": "in", "dst_key": st}]
    recs = [{"key": st, "body": {"kind": "Setup", "shape": "Setup/1", "name": name, "version": major * 10000 + minor * 100 + patch}, "grants": seen}]
    if kind:
        recs.append({"key": "kind:%s/%s" % (low, kind.lower()), "links": inside, "grants": seen,
                     "body": {"kind": "Kind", "name": kind, "shape": "Kind/2", "mode": "refuse", "fields": fields or {field: {"required": True}}}})
    if tool:
        recs.append({"key": "tool:%s/note" % low, "links": inside, "grants": seen,
                     "body": {"kind": "Tool", "name": "%s_note" % low, "description": "Note", "input": {"type": "object", "properties": {}}, "steps": []}})
    if decl:
        recs.append({"key": "decl:%s" % low, "links": inside, "grants": seen,
                     "body": {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": decl, "value": True}})
    return {"package": name, "scope": scope, "version": ver, "records": recs + [dict(r, links=r.get("links", inside)) for r in extra]}
# ---- how the tests of reading ask: a record made by its writer, a find read to its last page, a wait for a state
FIND = "SELECT id::text, seq FROM core_find(%s, %s, %s::jsonb, %s, NULL, NULL, %s, %s, %s, %s, 2000)"


def new(w, who, body):
    """a record written by `who`, as the API writes it"""
    return w.run(who, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else J(body),))[0][0]


def find(w, who, kind=None, words=None, cond=None, inside=None, ended=False, up=False, page=50):
    """every id the caller's find answers, all pages read with the cursor; -> list in the order given"""
    out, below = [], None
    for _ in range(10000):
        rows = w.run(who, FIND, (kind, words, J(cond) if cond is not None else None, inside, ended, below, up, page))
        ids = [r for r in rows if r[0] is not None]
        out += [r[0] for r in ids]
        if not rows: return out
        below = rows[-1][1]
        if len(ids) < page and rows[-1][0] is not None: return out
    raise RuntimeError("find did not end")


def one_page(w, who, kind=None, words=None, page=50):
    return [r[0] for r in w.run(who, FIND, (kind, words, None, None, False, None, False, page)) if r[0] is not None]


def until(state, seconds=10, every=0.05):
    """wait for a state, never for a time: -> True once state() holds, False when seconds pass first"""
    end = time.time() + seconds
    while time.time() < end:
        if state(): return True
        time.sleep(every)
    return False
import io
said = io.StringIO()   # what the worker prints in a Brain; shown when a check fails


class RunsBrain:
    """A brain on a fresh base with its worker (core/api/runs/worker.py, the product's own; only the lock that says which process leads is
    replaced): an operator, the worker's identity, a box of cards, and automations that each act as an identity of their own, held by a
    live setup."""
    def __init__(b, db):
        global batch, keys, limits, nodes, worker, loading
        import types
        sys.path[:0] = [REPO, os.path.join(REPO, "shared", "stand")]
        from psycopg_pool import ConnectionPool
        from core.api.records import batch, keys, nodes
        from core.api.limits import limits
        from core.api.request import postgres
        from core.api.runs import loading, worker
        from core.tests.api import stand_in   # noqa: F401  stand_in hands each folder what it asks of the ones above
        from fixtures.limits import limits_record
        J = json.dumps
        su, app = fresh_db(db); b.w = w = World(db, su, app)
        w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
        b.op = w.person(9961, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (b.op,))
        postgres.pool = ConnectionPool(dsn(real(db), "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
        keys.OPERATOR = b.op
        lj = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(lj)
        b.write([{"op": "node", "key": "operator:limits", "as": "l", "body": lj}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
        w.run(None, "SELECT core_worker_ensure()"); wk = w.one("SELECT core_worker()::text")
        for k in ("worker:queue", "worker:automations", "worker:stops"):
            w.link(b.op, wk, b.write([{"op": "node", "key": k, "body": {"kind": "Collection", "name": k}}])[0]["id"], CHANGE)
        w.run(b.op, "SELECT core_setting_set('worker_on', 'true')")
        b.box = b.write([{"op": "node", "body": {"kind": "Collection", "name": "cards"}}])[0]["id"]
        b.x = None
        from core.api.stream import leader
        b.keeping = leader.Keeping()

    def write(b, ops, by=None): return batch.write(by or b.op, ops)

    def automation(b, name, trigger, steps, may=None):
        """an automation acting as an identity of its own, which may change the box and each of `may`; -> (automation, identity)"""
        a = b.write([{"op": "node", "as": "a", "body": {"kind": "Automation", "name": name}}])[-1]["id"]
        me = b.write([{"op": "node", "key": "automation-identity:" + a, "body": {"kind": "Identity", "automation": a}}])[0]["id"]
        for n in [b.box] + list(may or []): b.w.link(b.op, me, n, CHANGE)
        rev = nodes.get_node(b.op, a)["rev"]
        made = b.write([{"op": "edit", "id": a, "rev": rev, "body": {"kind": "Automation", "name": name, "run_as": me, "scope": b.box, "trigger": trigger, "steps": steps}},
                        {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1", "holds": [me]}},
                        {"op": "link", "src": a, "dst": "s", "kind": "in"}])
        b.w.link(b.op, ALL, made[1]["id"], 110)   # SETUP: the landing on «all» in SQL; the API's {"op":"install"} has no core_install_begin (finds.md 1)
        return a, me

    def card(b, name, **fields):
        return b.write([{"op": "node", "as": "c", "body": dict({"kind": "Card", "name": name}, **fields)}, {"op": "link", "src": "c", "dst": b.box, "kind": "in"}])[0]["id"]

    def turn(b):
        import contextlib, types
        """one turn of the leading process: it reads the changes and runs what waits until nothing does. -> how many runs it ran"""
        if b.x is None:
            b.x = worker.Worker(b.op); b.x.L = types.SimpleNamespace(up=False, alone=lambda: True); assert b.x.on(), "the worker is not on"; b.x.active = True
        n = 0
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            for _ in range(3): b.keeping.tick(b.w.app); b.x.changed = True; b.x.triggers()   # the listener's tick numbers the stream
            while (r := b.x.claim_one()): b.x.run_held(r[0], r[1]); n += 1
        return n

    def settle(b):
        """turns until a turn runs nothing: a state, not a time"""
        for _ in range(10):
            if b.turn() == 0: return
        raise AssertionError("the worker still runs after 10 turns")

    def facts(b, node, kind):
        return b.w.rows("SELECT body, source, by::text FROM fact WHERE node = %s AND body->>'kind' = %s ORDER BY id", (node, kind))

    def last_run(b, a):
        """the automation's last run as the operator reads it: the run fact on the automation"""
        got = [f["body"] for f in nodes.node_or_none(b.op, a, ["run"])["facts"]]
        return got[-1] if got else None

    def runs(b, a):
        return [r[0] for r in b.w.rows("SELECT said FROM run WHERE automation = %s ORDER BY seq", (a,))]
# The API as people meet it, for the tests of its door (tests/api): the base made by fresh_db, its first operator, and the API's own
# process started on it, with a signing key made here and nowhere else. A test signs a person in and calls over HTTP, as the application does:
#     with lib.Api("leak") as api: ana = api.person("Ana"); status, answer = api.call("GET", "/v1/whoami", tok=ana.tok)
import json as _json, signal, socket, tempfile, urllib.error, urllib.request, uuid
import harness
if REPO not in sys.path: sys.path.insert(0, REPO)
READY_S = 20   # the API must say ready within this; a test then ends within 20 s


class Person:
    def __init__(s, pid, tok): s.id, s.tok = pid, tok


class Api:
    def __init__(s, name):
        s.name, s.proc, s.keys = name, None, tempfile.mkdtemp(prefix="door-")

    def __enter__(s):
        from core.api.request import caller_tokens
        s.tokens = caller_tokens
        fresh_db(s.name)
        s.operator = bootstrap(s.name, "operator@example.test")
        s.migrated()
        s.tokens.keygen(s.keys)
        s.key = s.tokens.load_key(os.path.join(s.keys, "signer.key"))
        with socket.socket() as k: k.bind(("127.0.0.1", 0)); s.port = k.getsockname()[1]
        s.base = "http://127.0.0.1:%d" % s.port
        env = dict(os.environ, BRAIN_DSN=harness.dsn(s.name, "core_app", APP_PW), BRAIN_PUBKEY=os.path.join(s.keys, "signer.pub"),
                   API_PORT=str(s.port), BIND_HOST="127.0.0.1", BRAIN_POOL_MAX="4", BRAIN_POOL_MIN="1")
        s.log = open(os.path.join(s.keys, "api.log"), "w")
        s.proc = subprocess.Popen([sys.executable, "-B", "-m", "core.api.server.app"], cwd=REPO, env=env, stdout=s.log, stderr=subprocess.STDOUT)
        s.ready = None
        def ready():
            s.ready = s.call("GET", "/readyz")
            return s.ready[0] == 200
        s.until(ready, READY_S, lambda: "the API says ready; it said %s" % (s.ready,))
        return s

    def migrated(s):
        """what the deploy's migrate leaves beside the schema (shared/deploy/run/migrate): its record of the ledger's step, readable by core_app"""
        su = connect(s.name)
        su.execute(open(os.path.join(REPO, "shared", "deploy", "sql", "bookkeeping.sql")).read())
        seq, sha = [l.split()[:2] for l in open(os.path.join(REPO, "core", "sql", "steps", "ledger")) if l.strip() and not l.startswith("#")][-1]
        su.execute("INSERT INTO brain_deploy.schema_version (seq, sql_sha, build, compat_min) VALUES (%s, %s, 'test', %s)", (int(seq), sha, int(seq)))
        su.execute("GRANT USAGE ON SCHEMA brain_deploy TO core_app; GRANT SELECT ON brain_deploy.schema_version TO core_app")
        su.close()

    def __exit__(s, *a):
        if s.proc and s.proc.poll() is None:
            s.proc.send_signal(signal.SIGTERM)
            try: s.proc.wait(10)
            except subprocess.TimeoutExpired: s.proc.kill()
        s.log.close()
        return False

    def until(s, ok, seconds, what, may_end=False):
        """wait for a state, never for a time: ask again until ok() holds, and fail naming what did not come (what may be a function)"""
        said = lambda: what() if callable(what) else what
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not may_end and s.proc and s.proc.poll() is not None: raise SystemExit("the API ended before «%s»: %s" % (said(), s.tail()))
            try:
                if ok(): return
            except OSError: pass
            time.sleep(0.05)
        raise SystemExit("not within %d s: %s\n%s" % (seconds, said(), s.tail()))

    def tail(s):
        s.log.flush()
        with open(s.log.name) as f: return "".join([x for x in f if '"call":"health"' not in x][-15:])

    def token(s, pid, seconds=600): return s.tokens.mint(s.key, None, pid, seconds)

    def person(s, name):
        """a person signs in for the first time and makes their own record, at their own id"""
        pid = str(uuid.uuid4()); tok = s.token(pid)
        st, ans = s.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=tok)
        if st != 201: raise SystemExit("a person could not make their own record: %s %s" % (st, ans))
        return Person(pid, tok)

    def call(s, method, path, body=None, tok=None, headers=None, raw=False):
        """-> (status, JSON or text); with raw, (status, text, headers)"""
        h = dict(headers or {})
        if tok: h["Authorization"] = "Bearer " + tok
        data = None
        if body is not None: data = (body if isinstance(body, bytes) else _json.dumps(body).encode()); h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(s.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=15) as r: st, b, hd = r.status, r.read(), r.headers   # nosec B310: our own loopback
        except urllib.error.HTTPError as e: st, b, hd = e.code, e.read(), e.headers
        text = b.decode(errors="replace")
        if raw: return st, text, hd
        if (hd.get("Content-Type") or "").startswith("application/json"): return st, _json.loads(text or "null")
        return st, text

    def mcp(s, tok, method, params=None, rid=1):
        """one JSON-RPC message to /mcp -> (status, answer)"""
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None: msg["params"] = params
        return s.call("POST", "/mcp", msg, tok=tok, headers={"Accept": "application/json, text/event-stream"})


class Promises:
    """one line printed for each promise looked at; exit 1 when one does not hold. The last line names those that do not, so a
    runner that keeps one line keeps them."""
    def __init__(s): s.bad = []
    def add(s, what, ok, got=None):
        print("%s %s%s" % ("ok  " if ok else "FAIL", what, "" if ok else "  (came: %s)" % str(got)[:300]), flush=True)
        if not ok: s.bad.append("%s (came: %s)" % (what, str(got)[:200]))
    def done(s, name):
        print("%s: %s" % (name, "holds" if not s.bad else "%d do not hold: %s" % (len(s.bad), " | ".join(s.bad))), flush=True)
        sys.exit(1 if s.bad else 0)

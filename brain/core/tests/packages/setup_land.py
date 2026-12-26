"""Landing and ending a setup (core/sql/packages/kinds.sql): an ended setup does not land, and a setup's end and its landing wait for each other (the
setup's row; lock 7110 for one that is landed). A holder of change on a new version, no operator, ends it while it is being installed. On a brain first-operator.sql made:
  1 ended before its landing: the landing is refused, on "all" and on a person, and the older version's declarations stay;
  2 brought back it lands, and the declarations are the new version's;
  3 ended while its landing is open: the end waits, then meets the landing and is refused; a landing that fails lets the end through;
  4 its landing while its end is open: the landing waits, then is refused; an end that fails lets the landing through;
  5 an undo of the older version that waited for the newer one's landing copies nothing back;
  6 the end and undo of what is not landed on "all", a new version of a package included, take no lock 7110, and an ended setup lets go
    of the ids it held;
  7 a batch that edits the body, ends and edits it back hides nothing; a landed setup whose body was edited is still the operator's to end;
  8 no circle between a landing and another's end.
Acts run as core_app with core.caller set, as brain-api sets it; the superuser reads."""
import json, threading, time
import psycopg
from lib import *

C = Checks(); J = json.dumps
DB = "core_setup_land"
su, app = fresh_db(DB); w = World(DB, su, app)
ROOT = bootstrap(DB, "root@setup-land.example")
END, UNEND, LAND = "SELECT core_end(%s, 'person')", "SELECT core_unend(%s, 'person')", "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"


def code(caller, sql, p=None):
    """'done' or the refusal's SQLSTATE"""
    try:
        with As(w.app, caller) as c: c.execute(sql, p)
        return "done"
    except psycopg.Error as e: return e.sqlstate


def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def setup(name, version, *keys, **body):
    s = mk(ROOT, dict({"kind": "Setup", "name": name, "version": version}, **body)); w.link(ROOT, X, s, CHANGE)
    for k in keys: w.link(ROOT, mk(ROOT, {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": True}), s, IN)
    return s
def declared(): return {r[0] for r in w.run(X, "SELECT key FROM core_declarations() WHERE key LIKE 'sensor:l%%'", ())}
def ended(n): return w.one("SELECT count(*) FROM node_end WHERE node = %s", (n,)) == 1
def landed(name): return w.one("SELECT setup::text FROM landed WHERE scope = %s AND name = %s", (ALL, name))


def waits(pid):
    """that session waits for another's lock"""
    return w.one("SELECT cardinality(pg_blocking_pids(%s)) > 0", (pid,))


def beside(first, second, how="COMMIT"):
    """`first` runs and stays open; `second` begins beside it; once it waits for the first, that ends by `how`. Each is (caller, sql, params).
    -> (whether second waited, its 'done' or SQLSTATE)"""
    a, b, out = w.session(first[0]), w.session(second[0]), {}
    a.execute("BEGIN"); a.execute(first[1], first[2]); pid = b.info.backend_pid

    def go():
        try: b.execute("BEGIN"); b.execute(second[1], second[2]); b.execute("COMMIT"); out["r"] = "done"
        except psycopg.Error as e: out["r"] = e.sqlstate; b.execute("ROLLBACK")
    t = threading.Thread(target=go); t.start(); waited = False
    for _ in range(100):
        waited = waits(pid)
        if waited or "r" in out: break
        time.sleep(0.05)
    a.execute(how); t.join(30); a.close(); b.close()
    return waited, out.get("r")


X = w.person(9981, J({"kind": "Person", "name": "holds change, no operator"}))
V1 = setup("L", 1, "sensor:l1"); w.run(ROOT, LAND, (ALL, V1))
C.add("0 L v1 is landed and declares", declared() == {"sensor:l1"})

# ---- 1, 2 ended before the landing ----------------------------------------------------------------------------------------------
V2 = setup("L", 2, "sensor:l1", "sensor:l2")
C.add("1 X ends v2 before it lands", code(X, END, (V2,)) == "done" and ended(V2))
r = code(ROOT, LAND, (ALL, V2))
C.add("1 its landing is refused (23514): v1 is still the one landed, and its declarations stay", r == "23514" and landed("L") == V1 and declared() == {"sensor:l1"}, (r, declared()))
C.add("1 nor does it land on a person", code(X, LAND, (X, V2)) == "23514")
C.add("2 brought back, it lands, and v2 declares", code(ROOT, UNEND, (V2,)) == "done" and code(ROOT, LAND, (ALL, V2)) == "done"
      and landed("L") == V2 and declared() == {"sensor:l1", "sensor:l2"}, declared())

# ---- 3 an end beside an open landing --------------------------------------------------------------------------------------------
V3 = setup("L", 3, "sensor:l3")
r = beside((ROOT, LAND, (ALL, V3)), (X, END, (V3,)))
C.add("3 X's end waits for the open landing, then is refused (42501): v3 is landed, live, and declares", r == (True, "42501") and not ended(V3)
      and landed("L") == V3 and declared() == {"sensor:l3"}, (r, declared()))
V4 = setup("L", 4, "sensor:l4")
r = beside((ROOT, LAND, (ALL, V4)), (X, END, (V4,)), "ROLLBACK")
C.add("3 the landing fails: the end goes through, and v3 declares as before", r == (True, "done") and ended(V4) and landed("L") == V3 and declared() == {"sensor:l3"}, r)

# ---- 4 a landing beside an open end ---------------------------------------------------------------------------------------------
V5 = setup("L", 5, "sensor:l5")
r = beside((X, END, (V5,)), (ROOT, LAND, (ALL, V5)))
C.add("4 the landing waits for X's open end, then is refused (23514): v3 stays", r == (True, "23514") and ended(V5) and landed("L") == V3 and declared() == {"sensor:l3"}, r)
V6 = setup("L", 6, "sensor:l6")
r = beside((X, END, (V6,)), (ROOT, LAND, (ALL, V6)), "ROLLBACK")
C.add("4 the end fails: the landing goes through", r == (True, "done") and not ended(V6) and landed("L") == V6 and declared() == {"sensor:l6"}, r)

# ---- 5 an undo of the older version beside the newer one's landing --------------------------------------------------------------
V7 = setup("L", 7, "sensor:l7")
C.add("5 the root ends v6: nothing of L is declared", code(ROOT, END, (V6,)) == "done" and not declared())
r = beside((ROOT, LAND, (ALL, V7)), (ROOT, UNEND, (V6,)))
C.add("5 the root's undo of v6 waits for v7's landing: v6 is back, v7 alone declares", r == (True, "done") and not ended(V6) and declared() == {"sensor:l7"}, (r, declared()))

# ---- 6 the lock is a setup's alone; the held ids ----------------------------------------------------------------------------------
N = mk(X, {"kind": "Note", "name": "a note"}); D = setup("L", 8)
free = []
for n in (N, D):
    for q in (END, UNEND):
        a = w.session(X); a.execute("BEGIN"); a.execute(q, (n,))
        free.append(w.one("SELECT count(*) FROM pg_locks WHERE pid = %s AND locktype = 'advisory' AND objid = 7110", (a.info.backend_pid,)) == 0)
        a.execute("COMMIT"); a.close()
C.add("6 the end and the undo of a note and of a version that is not landed take no lock 7110", free == [True] * 4, free)
H = mk(ROOT, {"kind": "Identity", "name": "held"})
H1, H2 = setup("H1", 1, holds=[H]), setup("H2", 1, holds=[H])
r = [code(ROOT, LAND, (ALL, H1)), code(ROOT, LAND, (ALL, H2)), code(ROOT, END, (H1,)), code(ROOT, LAND, (ALL, H2)), code(ROOT, UNEND, (H1,))]
C.add("6 one setup an id: H2 lands only once H1, which held it, is ended; then H1 does not come back", r == ["done", "23514", "done", "done", "23514"], r)


# ---- 7 the body changed around an end --------------------------------------------------------------------------------------------
def edit(who, node, **kw):
    b = dict(json.loads(w.one("SELECT body FROM node WHERE id = %s", (node,))), **kw)
    return "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({k: v for k, v in b.items() if v is not None}), node)


for name, kw in (("version", {"version": None}), ("kind", {"kind": "Note"})):
    V9 = setup("L", 9, "sensor:l9"); whole = w.one("SELECT body FROM node WHERE id = %s", (V9,))
    a, b, out = w.session(X), w.session(ROOT), {}
    a.execute("BEGIN"); a.execute(*edit(X, V9, **kw)); a.execute(END, (V9,)); a.execute("UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (whole, V9))

    def go():
        try: b.execute("BEGIN"); b.execute(LAND, (ALL, V9)); b.execute("COMMIT"); out["r"] = "done"
        except psycopg.Error as e: out["r"] = e.sqlstate; b.execute("ROLLBACK")
    t = threading.Thread(target=go); t.start(); waited = False
    for _ in range(100):
        waited = waits(b.info.backend_pid)
        if waited or "r" in out: break
        time.sleep(0.05)
    a.execute("COMMIT"); t.join(30); a.close(); b.close()
    C.add("7 X drops the body's %s, ends v9 and puts the body back in one batch: the landing waits, then is refused (23514)" % name,
          waited and out.get("r") == "23514" and landed("L") == V7 and declared() == {"sensor:l7"}, (waited, out, declared()))
w.run(X, *edit(X, V7, kind="Note", version=None))
C.add("7 a landed setup whose body X made a note: X still does not end it (42501), and it declares", code(X, END, (V7,)) == "42501" and declared() == {"sensor:l7"}, declared())

# ---- 8 no circle: a landing that then edits N, beside one who edits N and then ends a setup of their own --------------------------
V10, OWN = setup("L", 10, "sensor:l10"), mk(X, {"kind": "Setup", "name": "X's own", "version": 1}); N2 = mk(X, {"kind": "Note", "n": 1}); w.link(X, ROOT, N2, CHANGE)
a, b = w.session(ROOT), w.session(X)
for s in (a, b): s.execute("SET lock_timeout = '5s'")
a.execute("BEGIN"); a.execute(LAND, (ALL, V10)); b.execute("BEGIN"); b.execute(*edit(X, N2, n=2))
try: b.execute(END, (OWN,)); b.execute("COMMIT"); r = "done"
except psycopg.Error as e: r = e.sqlstate; b.execute("ROLLBACK")
try: a.execute(*edit(ROOT, N2, n=3)); a.execute("COMMIT"); r2 = "done"
except psycopg.Error as e: r2 = e.sqlstate; a.execute("ROLLBACK")
a.close(); b.close()
C.add("8 X's end goes through beside the open landing, and the landing then edits the same note", (r, r2) == ("done", "done") and landed("L") == V10 and ended(OWN), (r, r2))

finish("setup_land", C, "an ended setup does not land; a setup's end and its landing wait for each other")

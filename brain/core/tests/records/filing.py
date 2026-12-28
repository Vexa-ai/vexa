"""filing.py · writes that file at the same time (sql/records/nesting.sql core_filing_lock, sql/access/guard.sql core_write_locks).

  1 which lock a write gets: shared for a record with nothing in it, alone for everything else, 40001 when it shared and then needs it
    alone while another write shares it
  2 two writes that file their own new records into one collection do not wait for each other; the first content of a collection and a grant
    on it do
  3 a storm of filings, moves, unfilings, grants, ended grants and new collections: every write is done, none by a deadlock, and what is kept
    beside the links (nesting, grants on collections, the word index) equals what the links alone say
  (a longer storm: filing.py <seconds>)
  4 crossing filings into two collections, with grants on both: no deadlock
"""
import json, os, random, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import psycopg
from lib import World, Checks, finish, ALL, closure_truth, closure_stored

w = World("core_filing"); su = w.su; C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
U = w.person(2, "a person"); FRIENDS = [w.person(10 + i, "friend %d" % i) for i in range(6)]
LINK = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
KEYS = "SELECT objid, mode FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objsubid = 1 AND objid = 7005 AND granted AND pid = %s"


def make(c, kind="Item", words="plain words"):
    return str(c.execute("SELECT core_node_new(%s)", (json.dumps({"kind": kind, "text": words}),)).fetchone()[0])


def lock(c, links, alone=False): c.execute("SELECT core_write_locks(%s, %s)", (json.dumps(links), alone))


def new(kind="Item"):
    with w.app.transaction():
        w.app.execute("SELECT set_config('core.caller', %s, true)", (U,)); return make(w.app, kind)


def refused(f):
    try: f(); return None
    except psycopg.Error as e: return e.sqlstate


def deadlocks():
    time.sleep(1.2); su.execute("SELECT pg_stat_clear_snapshot()")
    return su.execute("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()").fetchone()[0]


K, L, OLD = new("Collection"), new("Collection"), new()
w.link(U, OLD, K, 5)

# 1 · which lock
a = w.session(U)
def mode(links, alone=False, then=None):
    a.execute("BEGIN"); lock(a, links, alone); st = refused(then) if then else None
    m = [] if st else sorted(r[1] for r in su.execute(KEYS, (a.info.backend_pid,)).fetchall())
    a.execute("ROLLBACK"); return st or m
C.add("1 filing a record the write makes: shared", mode([{"kind": 5, "dst": K}], then=lambda: a.execute(LINK, (make(a), K, 5))) == ["ShareLock"])
C.add("1 filing one that was there, with nothing in it: shared", mode([{"kind": 5, "src": OLD, "dst": L}]) == ["ShareLock"])
C.add("1 filing a collection that holds something: alone", mode([{"kind": 5, "src": K, "dst": L}]) == ["ExclusiveLock"])
C.add("1 an unfiling, an ended member link, an ended change link: alone",
      [mode([dict(x, ends=True)]) for x in ({"kind": 5, "src": OLD, "dst": K}, {"kind": 1, "src": U, "dst": K}, {"kind": 3, "src": U, "dst": K})] == [["ExclusiveLock"]] * 3)
C.add("1 asked for alone: alone", mode([{"kind": 5, "dst": K}], True) == ["ExclusiveLock"])
C.add("1 a grant on a collection with content shares it, on one without takes nothing",
      (mode([{"kind": 2, "src": FRIENDS[0], "dst": K}]), mode([{"kind": 2, "src": FRIENDS[0], "dst": L}])) == (["ShareLock"], []))
b = w.session(U); b.execute("BEGIN"); lock(b, [{"kind": 5, "dst": K}])          # another write shares the lock meanwhile
C.add("1 shares it, then files a collection that holds something, beside another that shares: 40001",
      mode([{"kind": 5, "dst": L}], then=lambda: a.execute(LINK, (K, L, 5))) == "40001")
C.add("1 shares it, then unfiles, beside another that shares: 40001",
      mode([{"kind": 5, "dst": L}], then=lambda: a.execute("DELETE FROM link WHERE src = %s AND kind = 5", (OLD,))) == "40001")
b.execute("ROLLBACK"); b.close()
C.add("1 shares it, then unfiles, with nobody else sharing: it takes it alone at once",
      mode([{"kind": 5, "dst": L}], then=lambda: a.execute("DELETE FROM link WHERE src = %s AND kind = 5", (OLD,))) == ["ExclusiveLock", "ShareLock"])
def nested():
    k = make(a, "Collection"); a.execute(LINK, (k, K, 5)); a.execute(LINK, (make(a), k, 5))
C.add("1 a new collection with a new record in it: shared", mode([{"kind": 5, "dst": K}], then=nested) == ["ShareLock"])
a.execute("BEGIN"); a.execute(LINK, (make(a), K, 5)); m = [r[1] for r in su.execute(KEYS, (a.info.backend_pid,)).fetchall()]; a.execute("ROLLBACK")
C.add("1 a write that asked for nothing and files a new record shares it", m == ["ShareLock"], m)


# 2 · who waits
def waits(first, second):
    """does `second` wait while `first` is open? Both get (connection)"""
    x, y, done = w.session(U), w.session(U), threading.Event()
    x.execute("BEGIN"); first(x)
    def go(): y.execute("BEGIN"); second(y); done.set(); y.execute("COMMIT")
    t = threading.Thread(target=go); t.start(); free = done.wait(1.0); x.execute("COMMIT"); t.join(20); x.close(); y.close()
    return not free
def files(k): return lambda c: (lock(c, [{"kind": 5, "dst": k}]), c.execute(LINK, (make(c), k, 5)))
C.add("2 two writes file new records into one collection: neither waits", not waits(files(K), files(K)))
C.add("2 into two collections: neither waits", not waits(files(K), files(new("Collection"))))
C.add("2 the first content of a collection: the second write waits", waits(files(L), files(L)))
M = new("Collection")
def grant(k):
    def go(c):
        for _ in range(2):                                      # it waited while the collection got its first content: 40001, start again
            try: lock(c, [{"kind": 2, "src": FRIENDS[1], "dst": k}]); c.execute(LINK, (FRIENDS[1], k, 2)); return
            except psycopg.errors.SerializationFailure: c.execute("ROLLBACK"); c.execute("BEGIN")
    return go
C.add("2 the first content and a grant on the collection: one waits, and the grant is kept",
      waits(files(M), grant(M)) and su.execute("SELECT count(*) FROM cgrant WHERE dst = %s AND src = %s", (M, FRIENDS[1])).fetchone()[0] == 1)


# 3 · the storm
def exact(tag):
    C.add(tag + ": nesting equals the links' own", closure_stored(su) == closure_truth(su))
    n = {f: su.execute("SELECT %s()" % f).fetchone()[0] for f in ("core_closure_check", "core_cgrant_check", "core_search_doc_check")}
    C.add(tag + ": the database's own checks count no difference", not any(n.values()), n)


SPACES = [new("Collection") for _ in range(8)]; DOCS = [new() for _ in range(40)]
errs, did, again = [], [0], [0]
SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 20
def storm(seed, until):
    r, c = random.Random(seed), w.session(U)
    while time.monotonic() < until:
        act, k, k2, d, f = r.random(), r.choice(SPACES), r.choice(SPACES), r.choice(DOCS), r.choice(FRIENDS)
        def once(alone):
            c.execute("BEGIN")
            if act < .45:                                       # new records, one of them in a collection of its own
                lock(c, [{"kind": 5, "dst": k}, {"kind": 5, "dst": k2}, {"kind": 2, "src": f, "dst": k}], alone)
                for x in (k, k2): c.execute(LINK, (make(c, words="storm %d" % seed), x, 5))
                n = make(c, "Collection"); c.execute(LINK, (n, k, 5)); c.execute(LINK, (make(c), n, 5))
                c.execute(LINK + " ON CONFLICT DO NOTHING", (f, k, 2))
            elif act < .65:                                     # a move, said to be a filing of something new: it starts again
                lock(c, [{"kind": 5, "dst": k}], alone)
                c.execute("DELETE FROM link WHERE src = %s AND kind = 5", (d,)); c.execute(LINK + " ON CONFLICT DO NOTHING", (d, k, 5))
            elif act < .75:
                lock(c, [{"kind": 5, "src": d, "ends": True}], alone); c.execute("DELETE FROM link WHERE src = %s AND kind = 5", (d,))
            elif act < .9:
                lock(c, [{"kind": 2, "src": f, "dst": k}], alone); c.execute(LINK + " ON CONFLICT DO NOTHING", (f, k, 2))
            else:
                lock(c, [{"kind": 2, "src": f, "dst": k, "ends": True}], alone); c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (f, k))
            c.execute("COMMIT"); did[0] += 1
        for tried in range(4):
            try: once(tried > 0); break
            except psycopg.Error as e:
                c.execute("ROLLBACK")
                if e.sqlstate == "40001" and tried < 3: again[0] += 1; continue
                errs.append((e.sqlstate, str(e)[:120])); break
    c.close()
d0 = deadlocks(); until = time.monotonic() + SECS
ts = [threading.Thread(target=storm, args=(i, until)) for i in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
d1 = deadlocks()
C.add("3 the storm: %d writes done, %d started again, no other refusal" % (did[0], again[0]), did[0] > 100 and again[0] > 0 and not errs, errs[:3])
C.add("3 no deadlock (%s -> %s)" % (d0, d1), d0 == d1)
exact("3 after the storm")

# 4 · crossing filings
def cross(i):
    c = w.session(U); r = random.Random(100 + i)
    for _ in range(30):
        ks = [new_a, new_b] if i % 2 else [new_b, new_a]; fs = r.sample(FRIENDS, 3)
        links = [{"kind": 5, "dst": k} for k in ks] + [{"kind": 2, "src": f, "dst": k} for k in ks for f in fs]
        try:
            c.execute("BEGIN"); lock(c, links)
            for k in ks:
                c.execute(LINK, (make(c), k, 5))
                for f in fs: c.execute(LINK + " ON CONFLICT DO NOTHING", (f, k, 2))
            c.execute("COMMIT")
        except psycopg.Error as e: c.execute("ROLLBACK"); errs.append((e.sqlstate, str(e)[:120]))
    c.close()
new_a, new_b = new("Collection"), new("Collection"); errs.clear(); d0 = deadlocks()
ts = [threading.Thread(target=cross, args=(i,)) for i in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]; d1 = deadlocks()
C.add("4 240 writes across two empty collections, in both orders: all done, no deadlock (%s -> %s)" % (d0, d1), not errs and d0 == d1, errs[:3])
exact("4 after them")

finish("filing", C, "filings at the same time: new records share the lock, moves have it alone, what is kept stays exact")

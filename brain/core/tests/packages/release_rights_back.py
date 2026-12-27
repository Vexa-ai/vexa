"""A right that a release gave on a record of its package ends with the first version that no longer gives it, whether the record goes,
stays or comes back later; a right given by hand stays, and so does everything when a release is refused. With one Setup a package
and with a Setup a version, each in a brain of its own:
  1 a first version gives x change on two pages; by hand, y is given change on a third, and x on a fourth
  2 a next version drops the two pages; 3 a version brings them back without the right; 4 one gives it again; 5 one gives it to y
  6 a refused release; 7 the package ends
Then, with one Setup: a right given by hand in the same transaction as a release, before it and after it, stays; an erase
of the holder leaves no row naming them; the look at the next version reads the same pages with 30 and with 300 versions behind it;
and a right a release gave that a person then gives by hand is the hand's, so the next version that no longer gives it leaves it."""
import json, time

from lib import *

C = Checks(); J = lambda o: json.dumps(o, default=str, sort_keys=True)


def brain(on):
    w = World("rights_back_%s" % ("one" if on else "each")); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(on),))
    op = w.person(9931, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (op,))
    x, y = (w.person(9932 + i, J({"kind": "Person", "name": n})) for i, n in enumerate("xy"))
    key = lambda k: str(w.one("SELECT core_key_id_of(%s, %s)", (op, k)))

    def release(v, pages, holder=None):
        s = "setup:m/%d" % v; seen = [{"kind": "see", "holder": ALL}]; inside = [{"kind": "in", "dst_key": s}]
        recs = [{"key": s, "body": {"kind": "Setup", "name": "M", "version": v, "shape": "Setup/1"}, "grants": seen}]
        recs += [{"key": "page:m/p%d" % i, "body": {"kind": "Page", "name": "p%d" % i, "v": v}, "links": inside,
                  "grants": seen + ([{"kind": "change", "holder": holder}] if holder and i < 2 else [])} for i in pages]
        return [{"package": "M", "scope": "all", "version": "%d.0.0" % v, "records": recs}]

    def apply(rel):
        try:
            d = w.run(op, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
            if d.get("changes") and not d.get("in_the_way"): w.run(op, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))
            return d
        except psycopg.Error as e:
            return (e.sqlstate, e.diag.message_primary)

    def rights():
        """who of x and y holds change on which page, by a link"""
        return sorted("%s p%d" % ("x" if str(r[0]) == str(x) else "y", i) for i in range(4)
                      for r in w.rows("SELECT src FROM link WHERE dst = %s AND kind = 3 AND src IN (%s, %s)", (key("page:m/p%d" % i), x, y)))

    tag = "one Setup" if on else "a Setup a version"
    def step(name, act, want):
        a = act(); got = rights()
        C.add("%s, %s: %s" % (tag, name, ", ".join(want) or "nobody"), got == sorted(want), (got, str(a)[:200]))
        return a

    step("a first version gives x change on p0 and p1", lambda: apply(release(1, range(4), holder=x)), ["x p0", "x p1"])
    step("by hand: y change on p2, x on p3", lambda: (w.link(op, y, key("page:m/p2"), CHANGE), w.link(op, x, key("page:m/p3"), CHANGE)),
         ["x p0", "x p1", "y p2", "x p3"])
    step("a next version drops p0 and p1", lambda: apply(release(2, (2, 3))), ["y p2", "x p3"])
    step("a version brings them back without the right", lambda: apply(release(3, range(4))), ["y p2", "x p3"])
    step("a version gives x the right again", lambda: apply(release(4, range(4), holder=x)), ["x p0", "x p1", "y p2", "x p3"])
    step("a version gives it to y instead", lambda: apply(release(5, range(4), holder=y)), ["y p0", "y p1", "y p2", "x p3"])
    a = step("refused: a right for nobody", lambda: apply(release(6, (0,), holder=key("nobody"))), ["y p0", "y p1", "y p2", "x p3"])
    C.add("%s: ... it is refused" % tag, isinstance(a, tuple) or bool(a.get("in_the_way")), str(a)[:200])
    step("the package ends", lambda: apply([{"package": "M", "scope": "all", "version": "5.0.0", "records": []}]), ["y p2", "x p3"])


brain(True)
brain(False)


# ---- the same transaction, an erase, and the price of a long history
w = World("rights_back_places"); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
op = w.person(9941, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (op,))
x, y = (w.person(9942 + i, J({"kind": "Person", "name": n})) for i, n in enumerate("xy"))
HAS = w.one("SELECT to_regclass('release_right') IS NOT NULL")


def rel(v, holder=None, n=3):
    s = "setup:m/%d" % v; seen = [{"kind": "see", "holder": ALL}]; inside = [{"kind": "in", "dst_key": s}]
    return [{"package": "M", "scope": "all", "version": "%d.0.0" % v, "records": [{"key": s, "body": {"kind": "Setup", "name": "M", "version": v, "shape": "Setup/1"}, "grants": seen}] +
             [{"key": "page:m/p%d" % i, "body": {"kind": "Page", "name": "p%d" % i, "v": v}, "links": inside,
               "grants": seen + ([{"kind": "change", "holder": holder}] if holder and i == 0 else [])} for i in range(n)]}]


def put(who, at, r, before=None, after=None):
    """look, then write in one transaction with what is done by hand before and after the write in it"""
    try:
        where, there = (", at => %s", (at,)) if at else ("", ())
        d = w.run(who, "SELECT core_apply(%s::json, only_try => true" + where + ")", (J(r),) + there)[0][0]
        with As(w.app, who) as c:
            if before: c.execute(*before)
            c.execute("SELECT core_apply(%s::json, looked_at => %s" + where + ")", (J(r), d["digest"]) + there)
            if after: c.execute(*after)
        return d
    except psycopg.Error as e:
        return (e.sqlstate, e.diag.message_primary)


rec = lambda place, i: str(w.one("SELECT core_apply_id(core_keeper(%s), NULL, %s)", (place, "page:m/p%d" % i)) if place else
                           w.one("SELECT core_key_id_of(%s, %s)", (op, "page:m/p%d" % i)))
has = lambda who, n: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (who, n)) == 1
put(op, None, rel(1, x))
hand = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)"
a = put(op, None, rel(4, x), before=(hand, (y, rec(None, 1))), after=(hand, (y, rec(None, 2))))
put(op, None, rel(5, x))
C.add("rights given by hand in the transaction of a release, before and after it, stay at its next version",
      has(y, rec(None, 1)) and has(y, rec(None, 2)), str(a)[:200])
if HAS:
    put(op, None, rel(6, y))
    st, why = "done", None
    try:
        with As(w.app, y) as c: c.execute("SELECT core_erase_self(%s)", ("rights-back:" + y,))
    except psycopg.Error as e: st, why = "refused", str(e)[:200]
    cols = [r[0] for r in w.rows("SELECT attname FROM pg_attribute WHERE attrelid = 'public.release_right'::regclass AND atttypid = 'uuid'::regtype AND attnum > 0")]
    left = sum(w.one("SELECT count(*) FROM release_right WHERE %s = %%s" % c, (y,)) for c in cols)
    C.add("the holder erased: no row names them, in any uuid column", st == "done" and cols and left == 0, (st, why, cols, left))

LOOK = "SELECT core_apply(%s::json, only_try => true)"
def pages(r):
    with As(w.app, op) as c:
        c.execute("SET LOCAL jit = off"); c.execute(LOOK, (J(r),))
        t0 = time.perf_counter(); c.execute(LOOK, (J(r),)); sec = time.perf_counter() - t0
        p = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + LOOK, (J(r),)).fetchone()[0][0]["Plan"]
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0), round(sec, 3)

v = 6; runs = {}
for n in (30, 300):
    while v < n:
        put(op, None, rel(v, x if v % 2 else None)); v += 1
    w.su.execute("VACUUM ANALYZE"); runs[n] = pages(rel(v + 1))
C.add("the look at the next version reads the same pages with 30 and with 300 versions behind it", runs[300][0] <= 1.25 * runs[30][0] + 50, runs)

# a right a release gave, given again by hand, is the hand's: the next version that no longer gives it leaves it
# (the API: a link already there is found, and a change right found so is made the hand's with core_release_right_hand)
put(op, None, rel(v + 2, x))
p0 = rec(None, 0)
again = w.act(op, hand, (x, p0))
HAND = w.one("SELECT to_regproc('core_release_right_hand') IS NOT NULL")
other = w.run(y, "SELECT core_release_right_hand(%s, %s)", (x, p0))[0][0] if HAND else None
rows = lambda: w.one("SELECT count(*) FROM release_right WHERE node = %s AND holder = %s", (p0, x)) if HAS else 0
C.add("one who may not change the record does not make a release's right the hand's", HAS and other is False and rows() == 1, (other, rows()))
made = w.run(op, "SELECT core_release_right_hand(%s, %s)", (x, p0))[0][0] if HAND else None
put(op, None, rel(v + 3))
C.add("a right a release gave and a person then gave by hand stays at the next version that no longer gives it",
      has(x, p0), (str(again)[:120], made, rows()))
print(J(runs))
finish("release_rights_back", C, "a right a release gave ends with the version that no longer gives it; a right given by hand stays")

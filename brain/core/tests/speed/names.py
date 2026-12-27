"""Finding a record by its name does not read the record's history, and every name that begins with one text is one range. A record at a name is written again at that name, its name is kept
once (the path a write at a name takes after it), found, and read back by the core, first on a record with 200 edits, then on one with
2,000. Pages by EXPLAIN (ANALYZE, BUFFERS) as core_app; the second must stay within 1.25 x the first + 50. Two kinds of record: one made
at its name, whose name is on its create record, and one made before names were kept, whose name was proven after its edits."""
import json
from lib import *

w = World("core_speed_names"); su = w.su; C = Checks(); J = json.dumps
P = w.person(9901, J({"kind": "Person", "name": "writer"}))
PAD = "x" * 400                                  # an edit keeps the whole earlier body: a few rows a page, as real notes

def edited(n, times):
    with As(w.app, P) as c:
        for i in range(times): c.execute("UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note", "i": i, "pad": PAD}), n))

def made_at(key, times):
    n = w.run(P, "SELECT id::text FROM core_node_key(%s, %s)", (key, J({"kind": "Note"})))[0][0]; edited(n, times); return n

def learned_late(key, times):
    n = w.one("SELECT core_key_id_of(%s, %s)::text", (P, key)); w.mk(P, "INSERT INTO node (id, body) VALUES (%s, %s)", (n, J({"kind": "Note"})))
    edited(n, times); w.run(P, "SELECT core_key_learn(%s, NULL)", (key,)); return n

def pages(sql, a, owner=False):
    with As(su if owner else w.app, P) as c:
        c.execute("SET LOCAL jit = off")
        c.execute(sql, a).fetchall()                 # once first: the plans and the catalog are read then, not counted
        p = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, a).fetchone()[0][0]
    return p["Plan"].get("Shared Hit Blocks", 0) + p["Plan"].get("Shared Read Blocks", 0)

def reads(made, late, size):
    m, l = "made%d" % size, "late%d" % size
    return {
        "write again at the name (made at it)": pages("SELECT * FROM core_node_key(%s, %s)", (m, J({"kind": "Note"}))),
        "keep the name once (made at it)": pages("SELECT core_key_learn(%s, NULL)", (m,)),
        "keep the name once (proven later)": pages("SELECT core_key_learn(%s, NULL)", (l,)),
        "find by name (proven later)": pages("SELECT core_key_find(%s, NULL)", (l,)),
        "the name of a record (proven later)": pages("SELECT * FROM core_node_key_of(%s)", (late,), owner=True),
    }

got = {}
for size in (200, 2000):
    made, late = made_at("made%d" % size, size), learned_late("late%d" % size, size)
    su.execute("VACUUM ANALYZE node")              # the edited row's dead versions are not history: autovacuum takes them
    got[size] = reads(made, late, size)
    C.add("the record with %d edits is found by its name" % size, w.run(P, "SELECT core_key_find(%s, NULL)::text", ("late%d" % size,))[0][0] == late)
for name in got[200]:
    a, b = got[200][name], got[2000][name]
    C.add("%s: does not grow with the record's history (200 -> 2,000 edits)" % name, b <= 1.25 * a + 50, "%d -> %d pages" % (a, b))
# every name that begins with one text (the setups of one package) reads what it finds, not the names beside it
PREFIX = "SELECT count(*) FROM node_key WHERE starts_with(key, %s)"
for i in range(5): w.run(P, "SELECT core_node_key(%s, '{}')", ("setup:pkg/%d" % i,))
def others(n, start):
    with As(w.app, P) as c:
        for i in range(start, n): c.execute("SELECT core_node_key(%s, '{}')", (("setup:pkh/%d" if i % 2 else "zz:%d") % i,))
prefix = {}
for size, start in ((200, 0), (2000, 200)):
    others(size, start); su.execute("VACUUM ANALYZE node_key")
    prefix[size] = pages(PREFIX, ("setup:pkg/",), owner=True)
C.add("the 5 setups of a package are found by their prefix", w.one(PREFIX, ("setup:pkg/",)) == 5)
C.add("every name with a prefix: does not grow with the names beside it (200 -> 2,000)", prefix[2000] <= 1.25 * prefix[200] + 50,
      "%d -> %d pages" % (prefix[200], prefix[2000]))
C.add("...and reads the index of names, not the table whole", "node_key_at" in json.dumps(
      w.one("EXPLAIN (FORMAT JSON) " + PREFIX, ("setup:pkg/",))), w.one("EXPLAIN (FORMAT JSON) " + PREFIX, ("setup:pkg/",)))
got[200]["every name with a prefix"], got[2000]["every name with a prefix"] = prefix[200], prefix[2000]
su.close(); w.app.close()
finish("names", C, "names at 200 -> 2,000 edits: " + "; ".join("%s %d -> %d" % (k, got[200][k], got[2000][k]) for k in got[200]),
       {k: [got[200][k], got[2000][k]] for k in got[200]}, "EXPLAIN as core_app (the name of a record as the owner, which alone may call it), jit off")

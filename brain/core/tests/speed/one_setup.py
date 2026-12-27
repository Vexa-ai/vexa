"""A release writes what changed, not what the package has had: the cost of a release, an edit and a record's keys does not follow the
number of versions before it.
A package of 300 records is released 31 times; each version changes records 0 to 2. Counted after version 1 and after version 31:
  1 the keys of an unchanged record (its live filings and its closure rows) are as many as after one version;
  2 an edit of that record reads and writes the same pages;
  3 the look at the next release reads the same pages.
Two more packages, of 300 and of 3,000 records, each release a version that changes 3 records:
  4 the write of the larger one costs what the smaller one's does in WAL. Its pages are printed: a release compares every record it
    sends, so they follow the size of the release, not its history.
A larger count may be no more than 1.25 x the smaller + 50. ONE_SETUP=1 switches the setting one_setup on before the first release;
PART=versions runs 1 to 3 alone, PART=write 4 alone.
It needs pg_stat_statements in shared_preload_libraries and pg_stat_statements.track = all."""
import json, os
from lib import *

C = Checks(); J = json.dumps; R = 300
w = World("speed_one_setup"); su = w.su; w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
su.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"); w.app.execute("SET statement_timeout = 0")   # a first install of 3,000 records
OP = w.person(9971, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
ON = os.environ.get("ONE_SETUP") == "1"; PART = os.environ.get("PART", "")
su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(ON),))


def release(pkg, v, n):
    s = "setup:%s/%d" % (pkg.lower(), v)
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records":
             [{"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]}] +
             [{"key": "page:%s/r%d" % (pkg.lower(), i), "body": {"kind": "Page", "name": "r%d" % i, "v": v if i < 3 else 0},
               "links": [{"kind": "in", "dst_key": s}]} for i in range(n)]}]


def counted(act):
    """(pages, WAL bytes) of the statements the act sends, triggers and functions inside them included"""
    su.execute("SELECT pg_stat_statements_reset()"); act()
    return tuple(int(x or 0) for x in su.execute("""SELECT sum(shared_blks_hit + shared_blks_read + shared_blks_dirtied), sum(wal_bytes)
        FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid WHERE d.datname = current_database() AND toplevel
         AND query NOT LIKE '%%pg_stat_statements%%'""").fetchone())


def look(rel): return w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
def put(rel): w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), look(rel)["digest"]))
def node(pkg, i): return str(w.one("SELECT core_key_id_of(%s, %s)", (OP, "page:%s/r%d" % (pkg.lower(), i))))
def keys(n): return w.one("SELECT (SELECT count(*) FROM link WHERE src = %s AND kind = 5 AND until IS NULL) + (SELECT count(*) FROM closure WHERE node = %s AND kind = 5)", (n, n))
def edit(n): return lambda: w.run(OP, "UPDATE node SET body = jsonb_set(body::jsonb, '{e}', to_jsonb(rev))::text, rev = rev + 1 WHERE id = %s RETURNING 1", (n,))


def at(v):
    """the counts of 1 to 3, after version v of P"""
    n = node("P", 10); edit(n)()                                       # the first edit fills the caches and plans
    nxt = release("P", v + 1, R); look(nxt)
    return {"keys": keys(n), "edit": counted(edit(n))[0], "look": counted(lambda: look(nxt))[0]}


one = thirty = {"keys": 0, "edit": 0, "look": 0}
if PART != "write":
    put(release("P", 1, R)); one = at(1)
    for v in range(2, 32): put(release("P", v, R))
    thirty = at(31)
    v, sid = w.rows("SELECT version, setup::text FROM landed WHERE name = 'P'")[0]
    C.add("the version in force is 31, on the Setup %s" % ("of version 1" if ON else "of version 31"),
          v == 31 and sid == str(w.one("SELECT core_key_id_of(%s, %s)", (OP, "setup:p/%d" % (1 if ON else 31)))))
for name, unit in (("keys", "keys of an unchanged record"), ("edit", "pages of its edit"), ("look", "pages of the look at the next release")):
    if PART == "write": break
    a, b = one[name], thirty[name]
    C.add("%s: %d after 1 version, %d after 31" % (unit, a, b), b <= (a if name == "keys" else 1.25 * a + 50))

writes = {300: (0, 0), 3000: (0, 0)}
for n in (300, 3000) if PART != "versions" else ():
    pkg = "Q%d" % n; put(release(pkg, 1, n)); nxt = release(pkg, 2, n); d = look(nxt)
    writes[n] = counted(lambda: w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(nxt), d["digest"])))
(p3, w3), (p30, w30) = writes[300], writes[3000]
if PART != "versions":
    print("     a release that changes 3 records reads %d pages of 300 records, %d of 3,000: it compares every record it sends" % (p3, p30))
    C.add("a release that changes 3 records: %d WAL bytes of 300 records, %d of 3,000" % (w3, w30), w30 <= 1.25 * w3 + 8192)
finish("one_setup", C, "one Setup %s: keys %d -> %d, edit %d -> %d pages, look %d -> %d pages, write of 3 %d -> %d pages"
       % ("on" if ON else "off", one["keys"], thirty["keys"], one["edit"], thirty["edit"], one["look"], thirty["look"], p3, p30),
       {"one": one, "thirty": thirty, "writes": writes})

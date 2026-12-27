"""A package released 31 times with one_setup off, then two releases more with it off (SIDE=off) or on (SIDE=on).
Each of the last three releases changes records 0 to 2 of 300; printed for each: the pages of its look, the pages and WAL of its
write and its seconds, and the pages of an edit of an unchanged record. Checked:
  on:  both releases after the switch keep the Setup of version 31, and each writes under a tenth of the WAL of version 31's;
  off: each release makes a Setup of its own, as before.
The filings that 31 versions left stay, so an edit costs what it cost before the switch, on both sides.
It needs pg_stat_statements in shared_preload_libraries and pg_stat_statements.track = all."""
import json, os, time
from lib import *

C = Checks(); J = json.dumps; R = 300
ON = os.environ.get("SIDE") == "on"
w = World("speed_one_setup_live"); su = w.su; w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
su.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"); w.app.execute("SET statement_timeout = 0")
OP = w.person(9961, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))


def switch(on): su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(on),))


def release(v):
    s = "setup:p/%d" % v
    return [{"package": "P", "scope": "all", "version": "%d.0.0" % v, "records":
             [{"key": s, "body": {"kind": "Setup", "name": "P", "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]}] +
             [{"key": "page:p/r%d" % i, "body": {"kind": "Page", "name": "r%d" % i, "v": v if i < 3 else 0},
               "links": [{"kind": "in", "dst_key": s}]} for i in range(R)]}]


def counted(act):
    su.execute("SELECT pg_stat_statements_reset()"); t = time.monotonic(); act(); t = time.monotonic() - t
    p, b = (int(x or 0) for x in su.execute("""SELECT sum(shared_blks_hit + shared_blks_read + shared_blks_dirtied), sum(wal_bytes)
        FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid WHERE d.datname = current_database() AND toplevel
         AND query NOT LIKE '%%pg_stat_statements%%'""").fetchone())
    return p, b, round(t, 2)


def look(rel): return w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
def key_id(k): return str(w.one("SELECT core_key_id_of(%s, %s)", (OP, k)))
EDIT = None


def edit(): w.run(OP, "UPDATE node SET body = jsonb_set(body::jsonb, '{e}', to_jsonb(rev))::text, rev = rev + 1 WHERE id = %s RETURNING 1", (EDIT,))


def measured(v):
    rel = release(v); lp = counted(lambda: look(rel))[0]; d = look(rel)
    wp, wb, s = counted(lambda: w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"])))
    edit(); ep = counted(edit)[0]
    setup = w.rows("SELECT setup::text FROM landed WHERE name = 'P'")[0][0]
    print("     version %d (%s): look %d pages; write %d pages, %d WAL bytes, %.2f s; edit %d pages; Setup of version %s"
          % (v, "on" if v > 31 and ON else "off", lp, wp, wb, s, ep, next((str(u) for u in range(1, v + 1) if key_id("setup:p/%d" % u) == setup), "?")))
    return {"look": lp, "write": wp, "wal": wb, "s": s, "edit": ep, "setup": setup}


switch(False)
for v in range(1, 31): w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(release(v)), look(release(v))["digest"]))
EDIT = key_id("page:p/r10"); edit()
before = measured(31)
switch(ON)
after = [measured(32), measured(33)]
if ON:
    C.add("on: both releases after the switch keep the Setup of version 31", all(a["setup"] == key_id("setup:p/31") for a in after))
    for v, a in zip((32, 33), after):
        C.add("on: version %d writes %d WAL bytes, under a tenth of version 31's %d" % (v, a["wal"], before["wal"]), a["wal"] * 10 < before["wal"])
else:
    C.add("off: each release makes a Setup of its own", [a["setup"] for a in after] == [key_id("setup:p/32"), key_id("setup:p/33")])
C.add("the version in force is 33", w.one("SELECT version FROM landed WHERE name = 'P'") == 33)
finish("one_setup_live", C, "one Setup switched %s after 31 versions: WAL %d -> %d, %d; look %d -> %d, %d pages; edit %d -> %d pages"
       % ("on" if ON else "off", before["wal"], after[0]["wal"], after[1]["wal"], before["look"], after[0]["look"], after[1]["look"],
          before["edit"], after[1]["edit"]), {"before": before, "after": after})

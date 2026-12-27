"""rights_readers.py · what each reader of a right's end and of sight marks costs, in pages, as histories grow: read from the change record
(the setting rights_read_rows off) and from the rows of rights in force (on).

  python3 rights_readers.py [small] [large]        prints one line of JSON; exit 1 when a reader read from the rows grows
Three axes, at a small and a large size: ended rights of one person, former holders of one record (and as many marks on it, and edits of
one permission), and other accounts, each with a permission's mark of its own. A cost holds when the large one is at most twice the small one
plus 50 pages. core_sight_left lists every marked link in the brain: upkeep, shown but not held to it.
"""
import json, os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lc import *

SMALL, LARGE = (int(a) for a in (sys.argv[1:3] if len(sys.argv) > 2 else (20, 2000)))
SET = "INSERT INTO core_setting (key, value) VALUES ('rights_read_rows', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"

def pages(w, caller, sql, args=()):
    """shared pages read or hit by one statement and the functions it calls"""
    with As(w.su, caller) as c:
        plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + sql, args))
    m = re.search(r"Buffers: shared ([^\n]*)", plan)
    return sum(int(x) for x in re.findall(r"(?:hit|read)=(\d+)", m.group(1))) if m else 0

def measure(n):
    w, op = world("speed_rights_readers_%d" % n)
    P, Z = person(w, 2, "P"), person(w, 3, "Z")
    notes = [r[0] for r in w.run(P, "SELECT core_node_new('{\"kind\": \"Note\", \"text\": \"n\"}')::text FROM generate_series(1, %s)", (n + 1,))]
    holders = [person(w, 1000 + i, "h%d" % i) for i in range(n)]
    one, g = notes[n], group(w, P, "team")
    with As(w.app, P) as c:                                       # a person's history, and a record's
        c.execute("INSERT INTO link (src, dst, kind) SELECT %s, x::uuid, 2 FROM unnest(%s::text[]) x", (Z, notes[:n]))
        c.execute("DELETE FROM link WHERE src = %s AND kind = 2 AND dst = ANY (%s::uuid[])", (Z, notes[:n]))
        c.execute("INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 2 FROM unnest(%s::text[]) x", (one, holders))
        c.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src = ANY (%s::uuid[])", (one, holders))
    perm = new(w, P, {"kind": "Grant", "name": "p"})
    w.run_owner(P, "INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'grant-sight', 'group', gen_random_uuid(),"
                   " 'grant', %s::text), 'grant-sight' FROM generate_series(1, %s)", (one, perm, n))          # marks of many groups on one record
    w.run_owner(P, "INSERT INTO fact (node, body, source) SELECT x::uuid, jsonb_build_object('kind', 'grant-sight', 'group', gen_random_uuid(),"
                   " 'grant', gen_random_uuid()), 'grant-sight' FROM unnest(%s::text[]) x", (notes[:max(n // 2, 10)],))   # other accounts' permissions
    for i in range(min(n, 400)):                                  # a permission's edits
        w.run_owner(P, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Grant", "name": "p", "v": i}), perm))
    w.run_owner(P, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note", "text": "no longer a permission"}), perm))
    w.su.execute("VACUUM ANALYZE")
    ask = {
        "core_right_ended, a person's history": (P, "SELECT core_right_ended(%s, %s, 2::smallint)", (Z, notes[0])),
        "core_right_ended, a record's former holders": (P, "SELECT core_right_ended(%s, %s, 2::smallint)", (holders[0], one)),
        "core_sight_gone, a record's former holders": (P, "SELECT core_sight_gone(%s, %s, 'grant-sight')", (one, g)),
        "core_sight_end, other accounts": (op, "SELECT core_sight_end(gen_random_uuid())", ()),
        "core_is_permission, a permission's edits": (P, "SELECT core_is_permission(%s)", (perm,)),
        "core_sight_left (upkeep)": (P, "SELECT count(*) FROM core_sight_left()", ()),
    }
    out = {}
    WK = w.one("SELECT id::text FROM core_worker_id")
    w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
    for on in (False, True):
        w.su.execute(SET, (J({"on": on}),))
        for k, (who, sql, args) in ask.items(): out[k + (", rows" if on else ", record")] = pages(w, who, sql, args)
        w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (holders[1 if on else 0], one))
        w.run(WK, "SELECT pg_sleep(1.2)")
        out["core_lapse_due, a record's former holders" + (", rows" if on else ", record")] = pages(w, WK, "SELECT * FROM core_lapse_due(500)")
    return out

small, large = measure(SMALL), measure(LARGE)
grows = [k for k in small if large[k] > 2 * small[k] + 50 and "upkeep" not in k]
print(json.dumps({"small": SMALL, "large": LARGE, "pages": {k: [small[k], large[k]] for k in small}, "grows": grows}))
sys.exit(1 if [k for k in grows if k.endswith("rows")] else 0)

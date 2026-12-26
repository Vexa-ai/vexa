"""The confirm record (core/sql/records/history.sql).
Hostile, all as core_app the way brain-api runs:
1. without core.via = 'confirm' the function refuses: each attempt sets nothing or another value;
2. with core.via set: no closing edit in this transaction -> refused; an edit to another revision -> refused; an edit by someone
   else -> refused; a caller without change on the node -> refused; a malformed sha or choice -> refused; two confirms in one act -> refused;
3. the happy path: edit at rev, then the record -> one fact, source confirm, body built from the typed values only, by the caller;
4. a client statement writing source "confirm" (reserved in code, not a row) or a look-alike ("Confirm", " confirm", "con-firm") is refused by the fact guard;
5. a stranger cannot read the record; the owner can (the read rule for reserved sources)."""
import json
import psycopg
from lib import *

DB = "core_confirm"
w = World(DB); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
OP = w.person(2, "operator"); ST = w.person(3, "stranger"); OT = w.person(4, "other editor")
R = w.node(OP, 100, json.dumps({"kind": "Request", "status": "open"}))
w.link(OP, OT, R, CHANGE)
REC = "SELECT core_confirm_record(%s, %s, %s, %s, %s, %s, %s, %s)"
SHA = "a" * 64
T = w.node(OP, 101, json.dumps({"kind": "Type", "name": "Request"}))
D = w.node(OP, 102, "approved text")
DSHA = __import__("hashlib").sha256(b"approved text").hexdigest()

def attempt(caller, via, edit_rev=None, edit_by=None, rec=(None, "Yes", None, None, None, None, None, None), c=None, two=False):
    """one transaction: optional core.via, optional edit at edit_rev by edit_by (default caller), then the record. -> 'done' or 'refused: ...'"""
    try:
        with As(c or w.app, caller) as x:
            if edit_by is not None and edit_by != caller:
                x.execute("SELECT set_config('core.caller', %s, true)", (edit_by,))
            if edit_rev is not None:
                x.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (json.dumps({"kind": "Request", "status": "answered"}), edit_rev + 1, R))
            x.execute("SELECT set_config('core.caller', %s, true)", (caller,))
            if via is not None: x.execute("SELECT set_config('core.via', %s, true)", (via,))
            x.execute(REC, (rec[0] or R,) + tuple(rec[1:]))
            if two: x.execute(REC, (rec[0] or R,) + tuple(rec[1:]))
            raise _Rollback()
    except _Rollback: return "done"
    except psycopg.Error as e: return "refused: " + str(e).split("\n")[0][:100]

class _Rollback(Exception): pass

rev = lambda: w.one("SELECT rev FROM node WHERE id = %s", (R,))
r0 = rev()

# 1. core.via
for via in (None, "", "sign", "Confirm", "confirm "):
    r = attempt(OP, via, edit_rev=r0, rec=(None, "Yes", r0, None, None, None, T, 1))
    C.add("core.via %r: refused" % (via,), r.startswith("refused") and "confirm door" in r, r)

# 2. with core.via but the act is wrong
C.add("no closing edit in this act: refused", attempt(OP, "confirm", rec=(None, "Yes", r0, None, None, None, T, 1)).startswith("refused"))
C.add("record names another revision than the edit's: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0 + 1, None, None, None, T, 1)).startswith("refused"))
C.add("edit made by someone else in the same act: refused", attempt(OP, "confirm", edit_rev=r0, edit_by=OT, rec=(None, "Yes", r0, None, None, None, T, 1)).startswith("refused"))
C.add("caller without change on the node: refused", attempt(ST, "confirm", rec=(None, "Yes", r0, None, None, None, T, 1)).startswith("refused"))
C.add("malformed approves_sha256: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, D, 1, "zz", T, 1)).startswith("refused"))
C.add("empty choice: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "", r0, None, None, None, T, 1)).startswith("refused"))
C.add("control character in choice: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Ye\ns", r0, None, None, None, T, 1)).startswith("refused"))
C.add("two records in one act: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, D, 1, DSHA, T, 1), two=True).startswith("refused"))
C.add("approves at another revision: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, D, 2, DSHA, T, 1)).startswith("refused"))
C.add("approves with another body sha: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, D, 1, SHA, T, 1)).startswith("refused"))
C.add("approves node without rev and sha: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, D, None, None, T, 1)).startswith("refused"))
C.add("the Type at another revision: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, None, None, None, T, 2)).startswith("refused"))
C.add("no Type named: refused", attempt(OP, "confirm", edit_rev=r0, rec=(None, "Yes", r0, None, None, None, None, None)).startswith("refused"))
C.add("nothing written by the refused acts", w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'confirm'", (R,)) == 0 and rev() == r0)

# 3. happy path, committed
with As(w.app, OP) as x:
    x.execute("SELECT set_config('core.via', 'confirm', true)")
    x.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (json.dumps({"kind": "Request", "status": "answered"}), r0 + 1, R))
    fid_ = x.execute(REC, (R, "Approve", r0, D, 1, DSHA, T, 1)).fetchone()[0]
f = w.rows("SELECT body, source, by::text FROM fact WHERE node = %s AND id = %s", (R, fid_))[0]
C.add("the press: one confirm fact, body from typed values only, by the caller", f[1] == "confirm" and f[2] == OP and f[0] ==
      {"op": "confirm", "choice": "Approve", "request_rev": r0, "approves_node": D, "approves_rev": 1, "approves_sha256": DSHA,
       "type_node": T, "type_rev": 1, "via": "confirm"}, f)
C.add("core.via does not outlive its transaction", w.run(OP, "SELECT coalesce(current_setting('core.via', true), '')")[0][0] == "")

# 4. the fact guard refuses the source from any client statement (and look-alikes), even with core.via set
for src in ("confirm", "Confirm", " confirm", "CON_FIRM", "con-firm"):
    r = w.act(OP, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"op\":\"confirm\",\"choice\":\"Yes\"}', %s)", (R, src))
    C.add("client fact with source %r: refused by the database" % src, r.startswith("refused"), r)
try:
    with As(w.app, OP) as x:
        x.execute("SELECT set_config('core.via', 'confirm', true)")
        x.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{}', 'confirm')", (R,))
    r = "done"
except psycopg.Error as e: r = "refused: " + str(e).split("\n")[0][:100]
C.add("client fact with source confirm while core.via is set: refused", r.startswith("refused"), r)

# 5. reading the record
seen = lambda who: w.run(who, "SELECT count(*) FROM fact WHERE node = %s AND source = 'confirm'", (R,))[0][0]
C.add("the owner reads the record", seen(OP) == 1)
C.add("a stranger does not", seen(ST) == 0)
VW = w.person(5, "viewer"); w.link(OP, VW, R, SEE)
C.add("a holder of see reads the Request but not its confirm record (read rule, as a reserved source)", seen(VW) == 0
      and w.run(VW, "SELECT count(*) FROM node WHERE id = %s", (R,))[0][0] == 1)
lo = w.one("SELECT min(tx)::text FROM fact WHERE node = %s", (R,)); hi = w.one("SELECT (max(tx)::text::bigint + 1)::text FROM fact WHERE node = %s", (R,))
st = lambda who: [r[0] for r in w.run(who, "SELECT source FROM core_stream(%s::numeric, %s::numeric, now(), 0, ARRAY[%s]::uuid[], 1000)", (lo, hi, R))]
C.add("the change stream lists the record to the owner, not to a holder of see", "confirm" in st(OP) and "confirm" not in st(VW), (st(OP), st(VW)))
C.add("no stored row: core_reserved_source holds no 'confirm' (reserved in code)", w.one("SELECT count(*) FROM core_reserved_source WHERE core_fold(source) = core_fold('confirm')") == 0)
C.add("core_app cannot call it with a forged caller argument (no such signature)", w.act(OP, "SELECT core_confirm_record(%s, 'Yes', 1, NULL, NULL, 'confirm')", (R,)).startswith("refused"))

# 6. two at once: somebody changes the Type while a person who may only see it presses. No lock is held on it: the function looks at its revision itself
PR = w.person(6, "presser"); w.link(OP, PR, T, SEE); other = app_conn(DB)
own = [w.node(PR, 110 + i, json.dumps({"kind": "Request", "status": "open"})) for i in range(2)]
change_type = lambda n: w.act(OP, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Type", "name": "Request", "n": n}), T), c=other)
def press(i, read, before=None, after=None):
    """the door's act: the Type read, the closing edit, the record; `before` and `after` the record another connection does its own"""
    try:
        with As(w.app, PR) as x:
            x.execute("SET LOCAL lock_timeout = '3s'"); x.execute("SELECT set_config('core.via', 'confirm', true)")
            if x.execute("SELECT rev FROM node WHERE id = %s", (T,)).fetchone()[0] != read: return "refused by the door"
            x.execute("UPDATE node SET body = %s, rev = 2 WHERE id = %s", (json.dumps({"kind": "Request", "status": "answered"}), own[i]))
            if before: C.add("the Type changes while the press is under way", before() == "done")
            x.execute(REC, (own[i], "Yes", 1, None, None, None, T, read))
            if after: C.add("a change of the Type does not wait for the press", after() == "done")
        return "done"
    except psycopg.Error as e: return "refused: " + str(e).split("\n")[0][:100]
other.execute("SET lock_timeout = '3s'"); left = lambda i: (w.one("SELECT rev FROM node WHERE id = %s", (own[i],)), w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'confirm'", (own[i],)))
C.add("he may not lock the Type, nor change it", w.act(PR, "SELECT 1 FROM node WHERE id = %s FOR SHARE", (T,)) != "seen" and w.act(PR, "UPDATE node SET rev = rev + 1 WHERE id = %s", (T,)) != "done")
r = press(0, 1, before=lambda: change_type(1)); C.add("changed before the record: refused, and nothing of the press stays", r.startswith("refused: ") and "definition" in r and left(0) == (1, 0), (r, left(0)))
r = press(1, 2, after=lambda: change_type(2)); C.add("changed after the record: the press stands and names the revision that was read", r == "done" and left(1) == (2, 1)
      and w.one("SELECT body->>'type_rev' FROM fact WHERE node = %s AND source = 'confirm'", (own[1],)) == "2", (r, left(1)))
other.close()

finish("confirmed", C, "confirm record: refused without the door's setting, without its own edit, from any client statement; written once from typed values", {}, "stand container")

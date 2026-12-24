"""apply.py offline, with a stand-in server and database: the input is checked before anything is read; dry_run and expect run one
path; the write ops start with op_begin and end with the landing; the hash is the same for the same diff and differs when the base
does; a conflict, and an expect that does not match, write nothing. core_apply_diff itself (core/sql/84-apply.sql) needs a database
and is not run offline."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import apply
from core.tests.api.stand_in import stand_in
import json, os, sys, threading, types, uuid
HERE = os.path.join(BRAIN, "core", "api"); 

marks = []
def ok(name, cond, detail=""):
    marks.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:300]))

class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
KINDS = {"member": 1, "see": 2, "change": 3, "same-as": 4, "in": 5, "owned_by": 6, "keeps": 7}
def U(x, what="id"):
    try: return str(uuid.UUID(str(x)))
    except Exception as e: raise Fail(400, "%s is not a uuid" % what) from e
def kind_of(k):
    if isinstance(k, int) and (1 <= k <= 7 or k >= 100): return k
    if isinstance(k, str) and k in KINDS: return KINDS[k]
    raise Fail(400, "unknown link kind")
def body_text(b):
    if isinstance(b, str) and isinstance(json.loads(b), dict): return b
    if not isinstance(b, dict): raise Fail(400, "a node body is a JSON object")
    return json.dumps(b, separators=(",", ":"))
def op_begin(c, a, r): pass

class Dry(Exception):
    def __init__(s, out): s.out = out

DB = {"diff": None, "calls": [], "args": [], "wrote": []}
class Cur:
    def __init__(s): s.r = None
    def execute(s, q, args=()):
        DB["calls"].append(q); DB["args"].append(args)
        s.r = (DB["diff"],) if "core_apply_diff" in q else (None,)
        return s
    def fetchone(s): return s.r
    def fetchall(s): return []      # commit_if_only's checks read stored kinds: none here

def write(caller, ops, pre=None, post=None, rid=None, dry=False, sent=None, make=None):
    dry = dry or S.AGENT.dry
    ops = make(Cur())
    out = [{"ok": o["op"]} for o in ops]
    out.append(post(None, out))
    if dry: return [dict(x, dry_run=True) for x in out]
    DB["wrote"].append(ops)
    return out

S = types.SimpleNamespace(Fail=Fail, KINDS=KINDS, U=U, kind_of=kind_of, kind_named=lambda k: 103, body_text=body_text,
                          OPS={"first": op_begin, "node": None}, op_begin=op_begin, AGENT=threading.local(), write=write)
S.AGENT.dry = False                # OPS: apply finds op_begin's name in it, whatever that name is
stand_in(S)

SETUP, T1, T2, OLD, COL = (str(uuid.uuid4()) for _ in range(5))
BASE = {"setup": OLD, "version": 10100, "rev": 1}
def diff(base=BASE, conflicts=()):
    return {"base": base, "setup": SETUP, "landing": True, "conflicts": list(conflicts),
            "items": [{"i": 0, "id": SETUP, "state": "create", "unend": False, "rev": None, "kind": "Setup", "links": [],
                       "grants": [{"kind": 2, "holder": apply.ALL}]},
                      {"i": 1, "id": T1, "state": "edit", "unend": False, "rev": 3, "kind": "Tool", "links": [{"kind": 5, "dst": SETUP}], "grants": []},
                      {"i": 2, "id": T2, "state": "same", "unend": True, "rev": 1, "kind": "Kind", "links": [{"kind": 5, "dst": SETUP}], "grants": []}],
            "retire": [{"id": OLD + "x", "kind": "Tool", "key": "tool:gone"}],
            "facts": {"misfits": [], "access": {"grants": [], "unknown": []}}}
ARGS = {"manager": "M", "setup": {"key": "setup:M/1", "body": {"kind": "Setup", "name": "M", "version": 10101},
                                  "grants": [{"kind": "see", "holder": apply.ALL}]},
        "desired": [{"key": "tool:a", "body": {"kind": "Tool", "name": "a"}, "links": [{"kind": "in", "dst_key": "setup:M/1"}]},
                    {"key": "kind:K", "body": "{\"kind\": \"Kind\", \"name\": \"K\"}", "links": [{"kind": "in", "dst_key": "setup:M/1"}]}]}

def call(args, dry=False, d=None):
    DB["diff"], DB["calls"], DB["args"] = d or diff(), [], []
    S.AGENT.dry = dry
    try: return apply.run("me", json.loads(json.dumps(args))), None
    except Fail as f: return None, f
    finally: S.AGENT.dry = False

# 1. the input, before anything is read
for name, a, dry in (("neither dry_run nor expect", ARGS, False), ("both", dict(ARGS, expect="0" * 64), True),
                     ("a bad expect", dict(ARGS, expect="xyz"), False), ("no manager", dict(ARGS, manager=""), True),
                     ("a setup not named the manager", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "N"}}), True),
                     ("a setup that is no Setup", dict(ARGS, setup={"key": "s", "body": {"kind": "Tool", "name": "M"}}), True),
                     ("an unknown field", dict(ARGS, desired=[{"key": "k", "body": {}, "id": "x"}]), True),
                     ("a grant in links", dict(ARGS, desired=[{"key": "k", "body": {}, "links": [{"kind": "see", "dst": apply.ALL}]}]), True),
                     ("a link in grants", dict(ARGS, desired=[{"key": "k", "body": {}, "grants": [{"kind": "in", "holder": apply.ALL}]}]), True),
                     ("a landing link", dict(ARGS, desired=[{"key": "k", "body": {}, "links": [{"kind": 110, "dst": apply.ALL}]}]), True),
                     ("dst and dst_key both", dict(ARGS, desired=[{"key": "k", "body": {}, "links": [{"kind": "in", "dst": apply.ALL, "dst_key": "x"}]}]), True),
                     ("a body that is no object", dict(ARGS, desired=[{"key": "k", "body": [1]}]), True),
                     ("owns that is no list", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "M", "owns": "k"}}), True),
                     ("an id on owns", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "M", "owns": [apply.ALL]}}), True),
                     ("an id on owns, no dashes", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "M", "owns": ["AB" * 16]}}), True),
                     ("a number on owns", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "M", "owns": [7]}}), True),
                     ("a key over 512 on owns", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "M", "owns": ["k" * 513]}}), True),
                     ("owns over 20,000", dict(ARGS, setup={"key": "s", "body": {"kind": "Setup", "name": "M", "owns": ["k%d" % i for i in range(20001)]}}), True)):
    r, f = call(a, dry)
    ok("1 refused, nothing read: " + name, f is not None and f.status == 400 and not DB["calls"], (r, f and f.msg))

# 2. a dry run: the diff answered, nothing kept, the lock taken before the diff is read
r, f = call(ARGS, dry=True)
ok("2 dry run answers the hash, base, ops and facts", f is None and set(r) >= {apply.HASH, "base", "ops", "facts", "written"} and r.get("dry_run"), (r, f))
ok("2 the manager's lock first, then the diff", DB["calls"] and "pg_advisory_xact_lock" in DB["calls"][0] and "core_apply_diff" in DB["calls"][1], DB["calls"])
ok("2 the manager's lock is in apply's own two-int key space, apart from 7005's", DB["args"][0][0] == apply.LOCK_SPACE and "%s, hashtext" in DB["calls"][0], DB["args"][:1])
r2, f2 = call(dict(ARGS, setup=dict(ARGS["setup"], body=dict(ARGS["setup"]["body"], owns=["tool:a", "kind:K"]))), dry=True)
ok("2 owns of keys passes", f2 is None and r2 and r2.get("dry_run"), f2 and f2.msg)
ok("2 nothing written", not DB["wrote"])
ok("2 ops per kind in facts", r["facts"]["ops"] == {"Setup": {"create": 1}, "Tool": {"edit": 1, "retire": 1}, "Kind": {"same": 1, "unend": 1}}, r["facts"]["ops"])
sha = r[apply.HASH]
ok("2 the same diff, the same hash", call(ARGS, dry=True)[0][apply.HASH] == sha)
ok("2 another base, another hash", call(ARGS, dry=True, d=diff(base=dict(BASE, rev=2)))[0][apply.HASH] != sha)
ok("2 another body, another hash",
   call(dict(ARGS, desired=[dict(ARGS["desired"][0], body={"kind": "Tool", "name": "b"})] + ARGS["desired"][1:]), dry=True)[0][apply.HASH] != sha)

# 3. expect: written only when the hash matches
r, f = call(dict(ARGS, expect="f" * 64))
ok("3 another hash: 409 apply_stale, nothing written", f is not None and f.status == 409 and f.extra.get("reason") == "apply_stale"
   and f.extra.get(apply.HASH) == sha and not DB["wrote"], (r, f and f.extra))
r, f = call(dict(ARGS, expect=sha))
ok("3 the hash: written", f is None and r[apply.HASH] == sha and len(DB["wrote"]) == 1 and not r.get("dry_run"), (r, f))
ops = DB["wrote"][0]
ok("3 op_begin first, the landing last", ops[0] == {"op": "first"} and ops[-1] == {"op": "link", "src": apply.ALL, "dst": SETUP, "kind": 110}, ops)
ok("3 create, unend, edit, links, end in that order",
   [o["op"] for o in ops] == ["first", "node", "unend", "edit", "link", "link", "link", "end", "link"], [o["op"] for o in ops])
ok("3 the create at the setup's key with its text", ops[1] == {"op": "node", "key": "setup:M/1", "body": json.dumps(ARGS["setup"]["body"], separators=(",", ":"))}, ops[1])
ok("3 the edit at the rev read, the body as sent", ops[3] == {"op": "edit", "id": T1, "rev": 3, "body": json.dumps(ARGS["desired"][0]["body"], separators=(",", ":"))}, ops[3])
ok("3 a grant is a link from its holder", {"op": "link", "src": apply.ALL, "dst": SETUP, "kind": 2} in ops, ops)
ok("3 the retire is an end", ops[-2] == {"op": "end", "id": OLD + "x", "reason": "retired"}, ops[-2])
ok("3 written counts the op answers", r["written"] == len(ops), r["written"])

# 4. a conflict: refused whole, listed, nothing written
DB["wrote"] = []
r, f = call(dict(ARGS, expect=sha), d=diff(conflicts=[{"key": "tool:a", "holder": ["N"], "why": "another manager"}]))
ok("4 a conflict: 409 apply_conflict with the list, nothing written", f is not None and f.status == 409 and f.extra.get("reason") == "apply_conflict"
   and f.extra.get("conflicts") == [{"key": "tool:a", "holder": ["N"], "why": "another manager"}] and not DB["wrote"], (r, f and f.extra))

# 5. no landing when the setup is the landed one
d = diff(); d["landing"] = False
r, f = call(ARGS, dry=True, d=d)
ok("5 no land op when the setup is already landed", f is None and not any(o["op"] == "land" for o in r["ops"]), r and r["ops"])

# 6. step 106: a record the core took into the manager (facts.adopted, core_apply_adoptable) is shown, hashed and judged as a key;
#    one it does not take stays a 409 (core/tests/99_apply_adopt.py runs the five checks themselves on a database)
ADOPT = [{"key": "tool:a", "id": T1, "kind": "Tool", "rev": 3, "by": "setup", "setup": OLD}]
def adopting(adopted=ADOPT):
    d = diff(); d["facts"] = dict(d["facts"], adopted=adopted); return d
r, f = call(ARGS, dry=True, d=adopting())
ok("6 adopt: the dry run shows facts.adopted, and the edit over it at the rev read",
   f is None and r["facts"].get("adopted") == ADOPT and any(o["op"] == "edit" and o["id"] == T1 and o["rev"] == 3 for o in r["ops"]), (r, f))
ok("6 adopt: the hash covers it (the same diff, nothing adopted, another hash)",
   r[apply.HASH] != call(ARGS, dry=True, d=adopting([]))[0][apply.HASH] and r[apply.HASH] == call(ARGS, dry=True, d=adopting())[0][apply.HASH])
DB["wrote"] = []
r2, f2 = call(dict(ARGS, expect=r[apply.HASH]), d=adopting())
ok("6 adopt: written with that hash", f2 is None and len(DB["wrote"]) == 1 and r2[apply.HASH] == r[apply.HASH], (r2, f2))
ok("6 adopted is a key of the closed list", "adopted" in apply.VOCAB)
DB["wrote"] = []
r3, f3 = call(dict(ARGS, commit_if_only=["op:create", "op:edit", "op:link", "op:grant", "op:retire", "op:land", "op:unend", "access.grants"]), d=adopting())
ok("6 adopt under commit_if_only without «adopted»: stopped on it, nothing kept", f3 is None and r3.get("committed") is False
   and "adopted" in r3.get("stopped", []) and not DB["wrote"], (r3, f3))
for case, why in (("2 another manager owns it", "moving between managers"), ("3 its body names another package", "in no setup"),
                  ("4 a revision by someone else", "in no setup"), ("5 another kind", "in no setup")):
    DB["wrote"] = []
    r, f = call(ARGS, dry=True, d=diff(conflicts=[{"key": "tool:a", "id": T1, "why": why}]))
    ok("6 not taken, " + case + ": 409 apply_conflict, nothing written", f is not None and f.status == 409
       and f.extra.get("reason") == "apply_conflict" and f.extra.get("conflicts")[0]["why"] == why and not DB["wrote"], (r, f and f.extra))

print("apply_test: %d/%d" % (sum(marks), len(marks)))
sys.exit(0 if all(marks) else 1)

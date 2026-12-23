"""worker_resume_test.py · next.resume (13 Dec 2026, mapping.v1): a paged mapping (next, offset or token) on a scheduled for_each
automation keeps its cursor per (automation, for_each node, mapping) across slots. Each slot is a new work item, so before, the cursor
(kept per item) was never read again: every slot started at offset 0, and a slot that reached next.limit with more left failed. With
resume the next slot goes on from where the last stopped, limit reached with more left ends the step ok, and the end of the list keeps
an empty cursor (the slot after starts at the first piece again). Without resume, and on any run that is not a for_each schedule,
nothing changes. Run for real in worker.py (Worker.request, kept_cursor: one read of a keyed fact kind) and automations.py (the mapping check) against in-memory
stand-ins (get_node with fact paging, write); the outside answer is a stand-in piece().

  python3 core/tests/states/worker_resume_test.py"""
import copy, json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys
import automations as A
import worker as W
import limits as LM
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


NODES, FACTS, SEQ = {}, {}, [0]                                  # FACTS: node -> [fact], oldest first; a fact id grows
def add(nid, body): NODES[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": OP}
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    q = q or {}; kinds = (q.get("fact_kinds") or [""])[0].split(",") if q.get("fact_kinds") else None
    lim = int((q.get("facts_limit") or ["50"])[0]); before = int(q["facts_before"][0]) if q.get("facts_before") else None
    fs = [f for f in reversed(FACTS.get(nid, [])) if (not kinds or f["body"].get("kind") in kinds) and (before is None or f["id"] < before)]
    page = fs[:lim]
    return dict(NODES[nid], facts=copy.deepcopy(page), facts_next=page[-1]["id"] if len(fs) > lim else None)
def write(caller, ops, pre=None, post=None):
    out = []
    for o in ops:
        if o.get("op") == "fact":
            SEQ[0] += 1; FACTS.setdefault(o["node"], []).append({"id": SEQ[0], "body": copy.deepcopy(o["body"]), "source": o.get("source")})
        out.append({"id": u(5000 + SEQ[0])})
    return out
W.S = types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP,
                            AGENT=types.SimpleNamespace(v=None))
W.act = lambda me, ops, cause: write(me, ops)

SCOPE, MID, MID_T = u(0x51), u(0x61), u(0x62)
N1, N2 = u(0x71), u(0x72)
OFF = {"kind": "Mapping", "each": "rows[*]", "key": "id", "node": {"in": SCOPE, "kind": "Row", "match": "rid"}, "fields": {"rid": "id"},
       "next": {"more": "has_more", "offset": "offset", "limit": 2}}
TOK = {"kind": "Mapping", "each": "rows[*]", "key": "id", "node": {"in": SCOPE, "kind": "Row", "match": "rid"}, "fields": {"rid": "id"},
       "next": {"token": "next", "arg": "page", "limit": 2}}

# ---- the declaration: next.resume is true or absent, on either form -------------------------------------------------------------------
check("resume: true fits the offset form", A.check_mapping(dict(OFF, next=dict(OFF["next"], resume=True))) is None,
      A.check_mapping(dict(OFF, next=dict(OFF["next"], resume=True))))
check("resume: true fits the token form", A.check_mapping(dict(TOK, next=dict(TOK["next"], resume=True))) is None)
for what, v in (("false", False), ("a string", "yes"), ("1", 1)):
    check("resume: %s is refused" % what, A.check_mapping(dict(OFF, next=dict(OFF["next"], resume=v))) is not None)
check("resume: a mapping without it still fits (every mapping written before)", A.check_mapping(OFF) is None and A.check_mapping(TOK) is None)

# ---- the run: a list of 7 rows, 2 per piece, limit 2 pieces a step ----------------------------------------------------------------------
ROWS = ["r%d" % k for k in range(7)]
SENT = []
def offset_piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
    o = args["offset"]; SENT.append(("off", o, rid))
    return {"rows": [{"id": x} for x in ROWS[o:o + 2]], "has_more": o + 2 < len(ROWS)}
def token_piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
    o = int(args.get("page") or 0); SENT.append(("tok", o, rid))
    return {"rows": [{"id": x} for x in ROWS[o:o + 2]], "next": str(o + 2) if o + 2 < len(ROWS) else None}

AUTOS = {}
def automation(aid, trigger, mid):
    b = {"kind": "Automation", "name": "t", "run_as": ME, "scope": SCOPE, "trigger": trigger,
         "steps": [{"action": "request", "connection": "c", "call": "rows.list", "mapping": mid, "args": {}}]}
    add(aid, b); AUTOS[aid] = NODES[aid]; return b

wk = W.Worker(OP); wk.wid = seedkeys.key_id(OP, "core:worker"); wk.vals = {}; wk.autos = AUTOS
wk.wrote = lambda ctx, cause, *a: cause                           # the loop guard is worker_chain_test's
def slot(aid, node, slot_n, piece=offset_piece):
    """one schedule slot's item for node: a new item id each slot, as schedules() queues it (every/<e>/<slot>/<nid>)"""
    item = str(W.uuid.uuid5(W.NS, "every/60/%d/%s/%s" % (slot_n, node, aid)))
    ab = W.body_of(AUTOS[aid]); ctx = {"node": node, "run_as": ME, "lim": A.effective(ab, W.LIMS, W.CEILS)[0]}
    wk.piece = piece; SENT.clear(); err = None
    try: wk.request(0, ab["steps"][0], ctx, ab, aid, item, {"automation": aid, "rev": 1, "item": item, "depth": 1})
    except (W.Failed, W.Refused) as e: err = e
    return [x[1] for x in SENT], err
def cursors(aid): return [f["body"] for f in FACTS.get(aid, []) if f["body"].get("kind", "").split(":")[0] == "cursor"]

FE = {"every": 60, "for_each": {"kind": "Row"}}
add(MID, dict(OFF, next=dict(OFF["next"], resume=True))); add(MID_T, dict(TOK, next=dict(TOK["next"], resume=True)))
MID_OLD = u(0x63); add(MID_OLD, OFF)
AR, AT, AO, AH, AP = u(0xA1), u(0xA2), u(0xA3), u(0xA4), u(0xA5)
automation(AR, FE, MID); automation(AT, FE, MID_T); automation(AO, FE, MID_OLD)
automation(AH, {"on": "fact", "kind": "Connection", "fact_kind": "hook"}, MID); automation(AP, {"every": 60}, MID)

# resume across slots (offset form): 7 rows, 2 pieces of 2 a slot
offs, err = slot(AR, N1, 1)
check("resume, slot 1: two pieces from offset 0, and limit reached with more left is no failure", offs == [0, 2] and err is None, (offs, str(err)))
c = cursors(AR)
check("resume, slot 1: one cursor fact, of the kind keyed by node and mapping, naming them and the item, holding the offset reached",
      len(c) == 1 and c[0]["value"] == "4" and c[0]["kind"] == "cursor:%s:%s" % (N1, MID) and c[0]["node"] == N1 and c[0]["mapping"] == MID and "item" in c[0], c)
bad = dict(c[0], kind="cursor")
check("resume: a cursor fact naming a node whose kind is not keyed by it is refused by the checker and the schema",
      A.check("mapping.schema.json#/$defs/cursor_fact", bad) is not None)
check("resume: the cursor fact fits mapping.v1's cursor_fact", A.check("mapping.schema.json#/$defs/cursor_fact", c[0]) is None,
      A.check("mapping.schema.json#/$defs/cursor_fact", c[0]))
offs, err = slot(AR, N1, 2)
check("resume, slot 2 (a new item): goes on from offset 4, reaches the end ok", offs == [4, 6] and err is None, (offs, str(err)))
check("resume, end of the list: the cursor kept is empty", cursors(AR)[-1]["value"] == "" and cursors(AR)[-1]["node"] == N1, cursors(AR)[-1])
offs, err = slot(AR, N1, 3)
check("resume, wrap: the slot after the end starts at offset 0 again", offs == [0, 2] and err is None, (offs, str(err)))
offs, err = slot(AR, N2, 3)
check("resume: another for_each node has its own cursor (starts at 0)", offs == [0, 2] and err is None, offs)
offs, err = slot(AR, N1, 4)
check("resume: node 1 goes on from its own cursor, not node 2's", offs == [4, 6], offs)
r1 = [x[2] for x in SENT]
check("resume: a piece's request id is the item's own (a new slot asks anew; a re-claimed item repeats its ids)",
      r1[1] == str(W.uuid.uuid5(W.NS, "%s/0@6" % str(W.uuid.uuid5(W.NS, "every/60/4/%s/%s" % (N1, AR))))), r1)

# 2,500 for_each nodes, every one resuming: a node's cursor is found in one read of its keyed kind, however many other nodes' slots
# (and their cursor facts on the same automation) came between (before: a look-back of 10 x 200 cursor facts, so past 2,000 nodes a
# node's cursor fell out and it started at offset 0 each slot)
MANY = [u(0x100000 + k) for k in range(2500)]
READS = []
real_get = W.S.get_node
def counted(caller, nid, q=None):
    if nid == AR and q and (q.get("fact_kinds") or [""])[0].startswith("cursor:"): READS.append(q)
    return real_get(caller, nid, q)
W.S.get_node = counted
first = [slot(AR, n, 10)[0] for n in MANY]
READS.clear(); second = [slot(AR, n, 11) for n in MANY]
W.S.get_node = real_get
check("2,500 nodes, slot 1: each reads offsets 0,2", all(o == [0, 2] for o in first), first[:3])
check("2,500 nodes, slot 2: every node resumes from its own offset 4 and ends ok (none restarts at 0)",
      all(o == [4, 6] and e is None for o, e in second), [x for x in second if x[0] != [4, 6]][:3])
check("2,500 nodes: one read of one keyed kind per node's cursor, newest 1 (no look-back window)",
      len(READS) == 2500 and all(q["facts_limit"] == ["1"] and q["fact_kinds"] == [W.resume_kind(n, MID)] for q, n in zip(READS, MANY)), READS[:2])
check("2,500 nodes: the automation holds 5,000+ resume cursor facts, far past the old 2,000 look-back",
      sum(1 for f in FACTS[AR] if f["body"]["kind"].startswith("cursor:")) >= 5000)

# resume, token form
offs, err = slot(AT, N1, 1, token_piece)
check("resume, token form, slot 1: two pieces, no failure, the next token kept for the node", offs == [0, 2] and err is None and cursors(AT)[-1]["value"] == "4", (offs, str(err), cursors(AT)))
offs, err = slot(AT, N1, 2, token_piece)
check("resume, token form, slot 2: goes on from the token kept, ends with an empty cursor", offs == [4, 6] and err is None and cursors(AT)[-1]["value"] == "", (offs, cursors(AT)))
offs, err = slot(AT, N1, 3, token_piece)
check("resume, token form, wrap: the slot after the end starts at the first piece", offs == [0, 2], offs)

# keyset paging (last form, 14 Dec 2026): the next piece asks after the last row's seq; the outside names a next while more is left
LAST = {"kind": "Mapping", "each": "rows[*]", "key": "id", "node": {"in": SCOPE, "kind": "Row", "match": "rid"}, "fields": {"rid": "id"},
        "next": {"last": "seq", "arg": "after", "more": "next", "limit": 2}}
check("last form fits, with and without resume", A.check_mapping(LAST) is None and A.check_mapping(dict(LAST, next=dict(LAST["next"], resume=True))) is None)
def last_piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
    a = int(args.get("after") or -1); SENT.append(("last", a, rid)); rows = [k for k in range(7) if k > a][:2]
    return {"rows": [{"id": "r%d" % k, "seq": k} for k in rows], "next": "https://x/?after=%d" % rows[-1] if rows and rows[-1] < 6 else None}
MID_L, AL, AL1 = u(0x64), u(0xA6), u(0xA7); add(MID_L, dict(LAST, next=dict(LAST["next"], resume=True))); automation(AL, FE, MID_L)
offs, err = slot(AL, N1, 1, last_piece)
check("resume, last form, slot 1: first piece with no after, then after the last seq; the last seq kept", offs == [-1, 1] and err is None and cursors(AL)[-1]["value"] == "3", (offs, str(err), cursors(AL)))
offs, err = slot(AL, N1, 2, last_piece)
check("resume, last form, slot 2: goes on after 3, then after 5; the end (next null) keeps the newest value read, 6 (a sync cursor)", offs == [3, 5] and err is None and cursors(AL)[-1]["value"] == "6", (offs, cursors(AL)))
offs, err = slot(AL, N1, 3, last_piece)
check("resume, last form, after the end: the next slot goes on after 6 (nothing new: one empty piece), never from the first", offs == [6] and err is None and cursors(AL)[-1]["value"] == "6", (offs, cursors(AL)))
ROWS_L = [7, 8]
def grown_piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
    a = int(args.get("after") or -1); SENT.append(("last", a, rid)); rows = [k for k in list(range(7)) + ROWS_L if k > a][:2]
    return {"rows": [{"id": "r%d" % k, "seq": k} for k in rows], "next": "u" if rows and rows[-1] < max(ROWS_L) else None}
offs, err = slot(AL, N1, 4, grown_piece)
check("resume, last form, new items since: read from after 6 only, the cursor moves to the newest, 8", offs == [6] and err is None and cursors(AL)[-1]["value"] == "8", (offs, cursors(AL)))
MID_L1 = u(0x65); add(MID_L1, dict(LAST, next=dict(LAST["next"], limit=10))); automation(AL1, {"every": 60}, MID_L1)
offs, err = slot(AL1, N1, 1, last_piece)
check("last form, no resume: every piece in one step, to the end", offs == [-1, 1, 3, 5] and err is None, (offs, str(err)))

# C1: a full piece of one value (its last value is the cursor it was asked with) is refused, never looped
def stuck_piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
    SENT.append(("stuck", args.get("after"), rid)); return {"rows": [{"id": "s%d" % len(SENT), "seq": 5}, {"id": "t%d" % len(SENT), "seq": 5}], "next": "u"}
MID_S, AS = u(0x66), u(0xA8); add(MID_S, dict(LAST, next=dict(LAST["next"], limit=10))); automation(AS, {"every": 60}, MID_S)
offs, err = slot(AS, N1, 1, stuck_piece)
check("last form, stall: the second piece asked after 5 ends on 5 again: refused naming the stall, after two pieces, no more sent",
      offs == [None, "5"] and isinstance(err, W.Refused) and "stalled" in str(err), (offs, str(err)))

# ---- unchanged: a mapping without resume, and resume on a run that is no for_each schedule --------------------------------------------
offs, err = slot(AO, N1, 1)
check("no resume (as before): limit reached with more left fails, naming the offset reached",
      offs == [0, 2] and isinstance(err, W.Failed) and "next.limit (2); the offset reached is 4" in str(err), (offs, str(err)))
c = cursors(AO)
check("no resume (as before): a cursor fact per piece, naming the item only", len(c) == 2 and [x["value"] for x in c] == ["2", "4"] and all("node" not in x for x in c), c)
offs, err = slot(AO, N1, 2)
check("no resume (as before): the next slot (a new item) starts at offset 0 again and fails the same way", offs == [0, 2] and isinstance(err, W.Failed), (offs, str(err)))
item = str(W.uuid.uuid5(W.NS, "every/60/2/%s/%s" % (N1, AO)))
ab = W.body_of(AUTOS[AO]); SENT.clear()
try: wk.request(0, ab["steps"][0], {"node": N1, "run_as": ME, "lim": A.effective(ab, W.LIMS, W.CEILS)[0]}, ab, AO, item, {"automation": AO, "rev": 1, "item": item, "depth": 1})
except W.Failed: pass
check("no resume (as before): a re-claimed item goes on from its own offset", [x[1] for x in SENT] == [4, 6], SENT)
offs, err = slot(AH, N1, 1)
check("resume on a hook run: pages as before (limit reached fails, no node cursor)", isinstance(err, W.Failed) and all("node" not in x for x in cursors(AH)), (offs, str(err), cursors(AH)))
offs, err = slot(AP, None, 1)
check("resume on a schedule without for_each: pages as before", isinstance(err, W.Failed) and all("node" not in x for x in cursors(AP)), (offs, str(err)))

# ---- next.cursor (15 Dec 2026): the argument is an op tree over the piece -------------------------------------------------------------
op = lambda name, *args: {"op": name, "args": list(args)}
g = lambda path: op("get", path)
def tree(nxt, **k): return dict(OFF, next=dict({"limit": 2, "resume": True}, **dict(nxt, **k)))
T_TOK = {"cursor": op("coalesce", g("answer.next"), ""), "arg": "page"}
T_OFF = {"cursor": op("if", op("coalesce", g("answer.has_more"), False), op("add", op("coalesce", op("to_int", g("cursor")), 0), op("len", g("items"))), ""), "arg": "offset", "as": "int"}
LAST_ID = op("field", op("last", g("items")), "seq")
T_LAST = {"cursor": op("if", op("eq", op("coalesce", g("answer.next"), ""), ""), "", LAST_ID), "arg": "after", "keep": op("coalesce", LAST_ID, g("cursor"), "")}
for n, t in (("token", T_TOK), ("offset", T_OFF), ("last", T_LAST)): check("cursor form, %s as a tree: fits" % n, A.check_mapping(tree(t)) is None, A.check_mapping(tree(t)))
def refuse(name, nxt, **top): check("cursor form refused: " + name, A.check_mapping(dict(OFF, **dict(top, next=nxt))) is not None)
refuse("the clock", {"cursor": op("now_plus", 0), "arg": "a"}); refuse("a {now} arg", {"cursor": op("concat", {"now": "time"}, "x"), "arg": "a"})
refuse("keep reads the clock", dict(T_TOK, resume=True, keep=op("now_plus", 0))); refuse("another root", {"cursor": g("record.x"), "arg": "a"})
refuse("a path like a root", {"cursor": g("answers"), "arg": "a"}); refuse("a copy", {"cursor": {"copy": "answer.next"}, "arg": "a"})
refuse("a plain path", {"cursor": "next", "arg": "a"}); refuse("no arg", {"cursor": g("answer.next")}); refuse("a cookie argument", dict(T_TOK, arg="x_session"))
refuse("as other than int", dict(T_TOK, **{"as": "string"})); refuse("keep without resume", dict(T_TOK, keep=g("cursor"))); refuse("two forms", dict(T_TOK, token="next"))
refuse("a computed field path", {"cursor": op("field", g("answer"), g("cursor")), "arg": "a"}); refuse("a field path with an index", {"cursor": op("field", g("answer"), "a[0]"), "arg": "a"})

def off_tree_piece(st, ctx, aid, me, on, mapping, mid, rid, args, *a, **k):
    check("as int: the argument is a whole number, absent on the first", "offset" not in args or type(args["offset"]) is int, args)
    return offset_piece(st, ctx, aid, me, on, mapping, mid, rid, dict({"offset": 0}, **args), *a, **k)
def text_piece(f):
    def g_(st, ctx, aid, me, on, mapping, mid, rid, args, *a, **k):
        check("no as: the argument is a text", all(isinstance(v, str) for v in args.values()), args); return f(st, ctx, aid, me, on, mapping, mid, rid, args, *a, **k)
    return g_
# each old form against its tree: the same pieces asked and the same cursor kept, slot by slot, over the end and the wrap
PAIRS = [("token", MID_T, T_TOK, token_piece, text_piece(token_piece)), ("offset", MID, T_OFF, offset_piece, off_tree_piece), ("last", MID_L, T_LAST, last_piece, text_piece(last_piece))]
for k, (n, old_mid, t, old, new) in enumerate(PAIRS):
    mid, a1, a2 = u(0xC0 + k), u(0xD0 + k), u(0xD8 + k); add(mid, tree(t)); automation(a1, FE, old_mid); automation(a2, FE, mid)
    for sl in range(1, 6):
        x, y = slot(a1, N1, sl, old), slot(a2, N1, sl, new)
        check("%s, old form and tree, slot %d: the same pieces" % (n, sl), x == y and x[1] is None, (x[0], str(x[1]), y[0], str(y[1])))
        check("%s, old form and tree, slot %d: the same cursor kept" % (n, sl), cursors(a1)[-1]["value"] == cursors(a2)[-1]["value"], (cursors(a1)[-1], cursors(a2)[-1]))
        check("%s, tree, slot %d: the fact fits the contract" % (n, sl), A.check("mapping.schema.json#/$defs/cursor_fact", cursors(a2)[-1]) is None)
    # a cursor fact the old form kept, then the Mapping changes to its tree: it goes on from there
    m2, a3 = u(0xE0 + k), u(0xE8 + k); add(m2, W.body_of(NODES[old_mid])); automation(a3, FE, m2)
    first = slot(a3, N1, 1, old); add(m2, tree(t)); second = slot(a3, N1, 2, new); want = [slot(u(0xD0 + k), N2, sl, old)[0] for sl in (1, 2)]
    check("%s: resumes from the cursor the old form kept" % n, [first[0], second[0]] == want and second[1] is None, (first[0], second[0], want, str(second[1])))

def answers(*xs):                              # a piece that gives these answers in turn
    todo = list(xs)
    def f(st, ctx, aid, me, on, mapping, mid, rid, args, *a, **k): SENT.append(("x", args.get("page"), rid)); return todo.pop(0)
    return f
def one(nxt, *xs, trigger=FE, k=[0x200]):
    k[0] += 2; add(u(k[0]), dict(OFF, next=nxt)); automation(u(k[0] + 1), trigger, u(k[0])); got = slot(u(k[0] + 1), N1, 1, answers(*xs)); return got, u(k[0] + 1)
R = lambda n: {"rows": [{"id": "a"}], **({} if n is None else {"next": n})}
RAW = {"cursor": g("answer.next"), "arg": "page", "limit": 3, "resume": True}
for n, v in (("absent", None), ("a list", ["x"]), ("an object", {"a": 1}), ("true", True), ("a fraction", 1.5), ("2049 characters", "x" * 2049)):
    (sent, err), aid = one(RAW, R(v))
    check("cursor %s: refused as not computed, no cursor kept" % n, isinstance(err, W.Refused) and "next.cursor did not compute" in str(err) and sent == [None] and not cursors(aid), (sent, str(err)))
for n, v in (("null", {"rows": [], "next": None}), ("false", R(False)), ("empty", R(""))):
    (sent, err), aid = one(RAW, v)
    check("cursor %s: the end" % n, err is None and sent == [None] and cursors(aid)[-1]["value"] == "", (sent, str(err)))
(sent, err), aid = one(RAW, R(0), R(7), R("x" * 2048)); check("cursor: whole numbers, 0 too, go on as text", err is None and sent == [None, "0", "7"] and cursors(aid)[-1]["value"] == "x" * 2048, (sent, str(err)))
(sent, err), aid = one(RAW, R("p"), R("p")); check("cursor: the same one again is refused, not looped", isinstance(err, W.Refused) and "stalled" in str(err) and sent == [None, "p"] and not cursors(aid), (sent, str(err)))
(sent, err), aid = one(dict(RAW, **{"as": "int"}), R("12"), R("p"), R("q")); check("as int: a cursor that is no whole number is refused before it is sent", isinstance(err, W.Refused) and "whole number" in str(err) and sent == [None, 12], (sent, str(err)))
(sent, err), aid = one(dict(RAW, keep=g("answer.sync")), R("")); check("keep that does not compute: refused, nothing kept", isinstance(err, W.Refused) and "next.keep did not compute" in str(err) and not cursors(aid), str(err))
(sent, err), aid = one(dict(RAW, keep=g("answer.sync")), dict(R(""), sync="S1")); check("keep: what is kept at the end", err is None and cursors(aid)[-1]["value"] == "S1", cursors(aid))
(sent, err), aid = one({"cursor": g("answer.next"), "arg": "page", "limit": 2}, R("a"), R("b"), trigger={"every": 60})
check("cursor, no resume: past the limit fails; each piece's cursor kept for the item", isinstance(err, W.Failed) and "next.limit (2)" in str(err) and [c["value"] for c in cursors(aid)] == ["a", "b"], (str(err), cursors(aid)))
(sent, err), aid = one(RAW, R("a"), R(None)); before = len(cursors(aid)); item1 = cursors(aid)
check("cursor: refused at the second piece: the slot keeps nothing new", isinstance(err, W.Refused) and before == 0, item1)
# what is kept stays when a later slot is refused
add(u(0x400), dict(OFF, next=dict(RAW, limit=1))); automation(u(0x401), FE, u(0x400)); slot(u(0x401), N1, 1, answers(R("k1"))); _, err = slot(u(0x401), N1, 2, answers(R(None)))
check("cursor: a refused slot leaves the cursor kept before as it was", isinstance(err, W.Refused) and [c["value"] for c in cursors(u(0x401))] == ["k1"], cursors(u(0x401)))
sent, err = slot(u(0x401), N1, 3, answers(R(""))); check("cursor: the slot after goes on from it", sent == ["k1"] and err is None, sent)

# every live mapping with next declares no resume: each keeps today's semantics
import glob
live = []
for p in glob.glob(os.path.join(seed_root(), "**", "mappings", "*.json"), recursive=True):
    try: m = json.load(open(p))
    except Exception: continue
    for b in (m if isinstance(m, list) else [m]):
        b = b.get("body", b) if isinstance(b, dict) else b
        if isinstance(b, dict) and isinstance(b.get("next"), dict): live.append((os.path.relpath(p, ROOT), b["next"]))
check("the live mappings with next (at least two) declare no resume: unchanged", len(live) >= 2 and all("resume" not in n for _, n in live), live)

print("worker_resume_test: %d ok, %d bad" % (OK[0], len(BAD)))
for b in BAD: print("  RED", b)
sys.exit(1 if BAD else 0)

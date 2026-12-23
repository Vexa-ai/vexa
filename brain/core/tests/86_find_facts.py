"""core/tests/86_find_facts.py · schema step 63 (core/sql/69-find-facts.sql): find reads a record's newest fact of a kind, and an inbox
declaration folds its items per a field. Through the door's own code (reads.find, inbox.folded/read, loaded by path, as 55_find).
1. record.facts.<kind>.at: past_within, lt, gt, exists and missing ask when that kind was last written on the record (the fact's own
   write time); only the kind named counts; the newest fact's body fields read too; by seq and sorted (order=at).
2. Sight: a change-only fact (source consent) counts only for a caller who may change the record; a see-only caller reads as if it
   were not there. A where with no record.facts path answers as before (a body field named facts still reads).
3. Paging: every match once through the cursor with a facts where; no empty answer with a cursor.
4. Speed: 3,000 records with 30 facts each (90,000 facts): the newest-of-a-kind lookup is one probe of fact_kind_newest (EXPLAIN),
   and a find with a facts where over all 3,000 answers in its time (printed).
5. inbox per: items fold into one line per distinct value of the field, newest item first, with its count; more when lines pass
   lim; b2_decl_bad takes per as a record field path and refuses record.facts, a non-string and a bad path."""
import importlib.util, json, os, sys, time, types, uuid
from lib import *

AUTO = os.path.join(REPO, "core", "api", "automations.py"); sys.path.insert(0, os.path.dirname(AUTO))   # it imports its own parts
spec = importlib.util.spec_from_file_location("automations", AUTO); A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)
spec = importlib.util.spec_from_file_location("reads", os.path.join(REPO, "core", "api", "reads.py")); R = importlib.util.module_from_spec(spec); spec.loader.exec_module(R)
spec = importlib.util.spec_from_file_location("inbox", os.path.join(REPO, "core", "api", "inbox.py")); I = importlib.util.module_from_spec(spec); spec.loader.exec_module(I)

su, app = fresh_db("core_find_facts"); w = World("core_find_facts", su, app); C = Checks()


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


LIM = {"list_nodes": 500, "find_scan": 50, "find_sort_nodes": 5000, "get_bytes": 16777216}
def _int(q, k, lo, hi, default):
    v = (q.get(k) or [None])[0]
    return default if v in (None, "") else int(v)
R.S = types.SimpleNamespace(Fail=Fail, U=lambda x, what="id": str(x), SEE="SELECT core_may_see(%s)", tx=lambda caller: As(app, caller),
                            limit=LIM.__getitem__, automations=A, _int=_int, kind_of=int, KIND_NAMES={},
                            fit_items=lambda p, v, nxt, room, after, nkey=None: (v, nxt, 0, None), entry_bytes=lambda k, v: 0, _flag=lambda q, k: (q.get(k) or [None])[0] == "1",
                            seedkeys=types.SimpleNamespace(sid=lambda key: str(uuid.uuid5(uuid.NAMESPACE_URL, key))), vouches=lambda by: False, op_wrote=lambda by: False)
R.list_orders = lambda name: []
I.S = types.SimpleNamespace(Fail=Fail, reads=R, tx=lambda caller: As(app, caller), automations=A, limit=LIM.__getitem__)
def find(caller, **q): return R.find(caller, {k: [v] for k, v in q.items()})
def ids(caller, **q): return [r["id"] for r in find(caller, **q)["results"]]
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body,))[0][0]
def fact(node, kind, ago_min, source="test", extra=None):   # a fact written ago_min minutes ago (as the stand's superuser: at is set)
    if source == "consent": su.execute("SET ROLE core_owner")              # a core-only source: as the core's own role
    su.execute("INSERT INTO fact (node, body, source, by, at) VALUES (%s, %s, %s, %s, now() - make_interval(mins => %s))",
               (node, json.dumps(dict({"kind": kind}, **(extra or {}))), source, P, ago_min))
    if source == "consent": su.execute("RESET ROLE")
W = lambda *conds: json.dumps({"all": list(conds)})
H = 3600

P = w.person(9901, "owner"); B = w.person(9902, "reader")

# 1. record.facts.<kind>.at
fresh, stale, never, other = (mk(P, json.dumps({"kind": "Plan", "name": n})) for n in ("fresh", "stale", "never", "other"))
for n in (fresh, stale, never, other): w.link(P, B, n, SEE)
fact(fresh, "plan_update", 30, extra={"what": "on time"}); fact(fresh, "plan_update", 60 * 30)
fact(stale, "plan_update", 60 * 30, extra={"what": "old"}); fact(stale, "note", 5)
fact(other, "note", 5)
quiet = lambda caller, **q: set(ids(caller, kind="Plan", **q))
C.add("1. past_within 1 h: only the record whose newest plan_update is 30 min old (another kind's fresh fact does not count)",
      quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "past_within", "value": H})) == {fresh})
C.add("...exists / missing: the records with a plan_update, and those with none",
      quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "exists"})) == {fresh, stale}
      and quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "missing"})) == {never, other})
old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 24 * H))
C.add("...lt / gt a time: last written before a day ago (stale), after it (fresh)",
      quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "lt", "value": old})) == {stale}
      and quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "gt", "value": old})) == {fresh})
C.add("...«went quiet»: has one, none in the last day", quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "exists"},
      {"path": "record.facts.plan_update.at", "op": "lt", "value": old})) == {stale})
C.add("...the newest fact's body fields read too (record.facts.plan_update.what)",
      quiet(P, where=W({"path": "record.facts.plan_update.what", "op": "eq", "value": "on time"})) == {fresh})
C.add("...sorted (order=at) answers the same set", set(ids(P, kind="Plan", order="at", where=W({"path": "record.facts.plan_update.at", "op": "past_within", "value": H}))) == {fresh})

# 2. sight; a body field named facts without a facts where
hid = mk(P, json.dumps({"kind": "Plan", "name": "hidden"})); w.link(P, B, hid, SEE)
fact(hid, "plan_update", 10, source="consent")
C.add("2. a change-only fact (source consent) counts for a caller who may change the record, not for a see-only reader",
      hid in quiet(P, where=W({"path": "record.facts.plan_update.at", "op": "exists"}))
      and hid not in quiet(B, where=W({"path": "record.facts.plan_update.at", "op": "exists"})))
own = mk(P, json.dumps({"kind": "Box", "facts": {"n": 3}}))
C.add("...a where with no record.facts path reads the body as before (its own facts field)",
      ids(P, kind="Box", where=W({"path": "record.facts", "op": "exists"})) == [own]
      and w.one("SELECT core_where_fact_kinds(%s::jsonb)", (W({"path": "record.facts.n", "op": "exists"}),)) == ["n"]
      and w.one("SELECT core_where_fact_kinds(%s::jsonb)", (W({"path": "record.name", "op": "exists"}),)) == [])

# 3. paging with a facts where, the scan bound small (find_scan 50)
rows = []
for i in range(160):
    n = mk(P, json.dumps({"kind": "Row", "i": i})); rows.append(n)
    if i % 11 == 0: fact(n, "touch", 5)
want = [n for i, n in enumerate(rows) if i % 11 == 0][::-1]
got, cur, bad = [], None, 0
while True:
    a = find(P, kind="Row", where=W({"path": "record.facts.touch.at", "op": "past_within", "value": H}), lim="4", **({"cursor": cur} if cur else {}))
    got += [r["id"] for r in a["results"]]; cur = a.get("cursor"); bad += bool(cur) and len(a["results"]) < 4
    if not cur: break
C.add("3. paging a facts where (1 in 11 match, find_scan 50, lim 4): every match once, in order, no short or empty answer with a cursor",
      got == want and bad == 0, "%d of %d, %d bad" % (len(got), len(want), bad))

# 4. speed on a realistic count
N, F = 3000, 30
w.run(P, "SELECT count(core_node_new(json_build_object('kind', 'Big', 'i', g)::text)) FROM generate_series(1, %s) g" % N)
su.execute("""INSERT INTO fact (node, body, source, by, at)
              SELECT n.id, json_build_object('kind', CASE WHEN g %% 3 = 0 THEN 'plan_update' ELSE 'note' END, 'g', g)::jsonb, 'test', %s,
                     now() - make_interval(mins => (abs(hashtext(n.id::text)) %% 20000) + g)
                FROM node n, generate_series(1, %s) g WHERE n.body LIKE '%%"Big"%%'""", (P, F))
su.execute("ANALYZE fact")
nf = w.one("SELECT count(*) FROM fact")
plan = "\n".join(r[0] for r in su.execute("""EXPLAIN SELECT ff.id FROM fact ff WHERE ff.node = (SELECT id FROM node WHERE body LIKE '%%"Big"%%' LIMIT 1)
                                               AND (ff.body->>'kind') = 'plan_update' ORDER BY ff.at DESC, ff.id DESC LIMIT 1""").fetchall())
C.add("4. the newest fact of a kind is one probe of fact_kind_newest (no scan of the record's facts) over %d facts" % nf,
      "fact_kind_newest" in plan and "Seq Scan on fact" not in plan, plan)
LIM["find_scan"] = 1000; LIM["list_nodes"] = 1000
wq = W({"path": "record.facts.plan_update.at", "op": "exists"}, {"path": "record.facts.plan_update.at", "op": "lt", "value": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 7 * 24 * H))})
t0 = time.time(); n_all, cur = 0, None
while True:
    a = find(P, kind="Big", where=wq, lim="1000", **({"cursor": cur} if cur else {})); n_all += len(a["results"]); cur = a.get("cursor")
    if not cur: break
secs = time.time() - t0
an = su.execute("""EXPLAIN (ANALYZE, BUFFERS) SELECT count(*) FROM node n WHERE n.body LIKE '%%"Big"%%'
                   AND (SELECT ff.at FROM fact ff WHERE ff.node = n.id AND (ff.body->>'kind') = 'plan_update' ORDER BY ff.at DESC, ff.id DESC LIMIT 1) < now() - interval '7 days'""").fetchall()
an = "\n".join(r[0] for r in an)
print(an)
C.add("...a find over all %d records with «last plan_update over 7 days ago» reads every one in %.3f s (%d match)" % (N, secs, n_all), secs < 5 and n_all > 0, secs)

# 5. inbox per
LIM["find_scan"] = 50
plans = [mk(P, json.dumps({"kind": "Plan", "name": "p%d" % i})) for i in range(3)]
steps = []
for i in range(25):
    steps.append(mk(P, json.dumps({"kind": "Step", "plan": plans[i % 3] if i % 5 else None, "title": "s%d" % i, "late": True})))
decl = {"title": "Late jobs", "kind": "Step", "where": {"all": [{"path": "record.late", "op": "eq", "value": True}]}, "per": "record.plan", "lim": 2, "show": ["title"]}
q = I.query_of(decl, ("person:%s" % P,))
calls = []; real_find = R.find
I.S.reads = types.SimpleNamespace(find=lambda me, qq: calls.append(1) or real_find(me, qq))
lines, more = I.folded(P, q, 2)
I.S.reads = R
C.add("5. inbox per: the fold reads its 25 items in one find call (as many as list_nodes allows)", len(calls) == 1 and q["lim"] == ["1000"], (len(calls), q["lim"]))
counts = {}
for i, s in enumerate(steps): counts.setdefault(json.dumps(plans[i % 3] if i % 5 else None), []).append(s)
newest = sorted(counts.items(), key=lambda kv: -steps.index(kv[1][-1]))
C.add("...one line per plan, newest first, each the newest item of its plan with its count; more past lim",
      [(l["per"], l["count"], l["id"]) for l in lines] == [(json.loads(k), len(v), v[-1]) for k, v in newest[:2]] and more is True, (lines, newest))
I.declarations = lambda: {"late": decl}
blk = I.read(P, ("person:%s" % P,))
C.add("...the block's items carry per and count, and the text says the count",
      blk and all("count" in it and "per" in it for it in blk[0]["items"]) and "(%d)" % blk[0]["items"][0]["count"] in I.text_of(blk), blk)
bad = lambda v: w.one("SELECT b2_decl_bad('inbox:x', %s::jsonb)", (json.dumps(v),))
base = {"title": "t", "kind": "Step", "where": {"all": []}}
C.add("...b2_decl_bad: per as a record field path passes; record.facts, a non-string, a bad path refused",
      bad(dict(base, per="record.plan")) is None and bad(dict(base, per="record.a.b")) is None and bad(base) is None
      and all(bad(dict(base, per=p)) is not None for p in ("record.facts.x", "plan", 3, "record.", "record.a-b")))
C.add("...a per the inbox cannot read is skipped (query_of None)", I.query_of(dict(decl, per="record.facts.x"), ("person:%s" % P,)) is None)

finish("86_find_facts", C, "find reads a record's newest fact of a kind (one index probe each), sight kept, paging whole; inbox folds per a field",
       numbers={"records": N, "facts": nf, "find_all_s": round(secs, 3)}, conditions="local PostgreSQL 17, core/sql at step 63; reads.find, inbox loaded by path")

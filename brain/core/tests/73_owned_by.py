"""owned_by on find and search: each result with a kind says which Type owns that kind, so a caller tells live
records from stale ones (a record no Type owns is substrate). core/api/reads.py's find and search are loaded by path (as
55_find.py does) and run against core_find as core_app, with the server's helpers stood in by S below (vouches answers true for the
operator alone; seedkeys.sid is the operator's key_id, the formula of core_key_id, checked in 0).
1. A kind whose Type sits at the operator's seed key type:<kind>, vouched and visible: owned_by is that Type's id, on find (by seq
   and ordered) and on search.
2. A kind no Type declares: owned_by null. A Type at another person's key, a Type whose current revision the operator did not write
   (not vouched), and a Type at type:<kind> that names another kind own nothing: null.
3. The core's own kinds (Person, Group, Collection, Setup, Tool, ...) answer "core"; a record with no kind (not JSON, or no kind
   field) carries no owned_by at all.
4. Sight: a Type hidden from the caller owns nothing for it (null), so the mark shows no more than the caller may read; granted, its
   id shows.
5. Cost: one Type read per call for the distinct kinds of the answer, never one per result; an empty answer reads none."""
import importlib.util, json, os, sys, types
from lib import *
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))   # automations.py imports its neighbours

AUTO = os.path.join(REPO, "core", "api", "automations.py")
spec = importlib.util.spec_from_file_location("automations", AUTO); A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)
sys.path.insert(0, os.path.join(REPO, "core", "api"))
spec = importlib.util.spec_from_file_location("seedkeys", os.path.join(REPO, "core", "api", "seedkeys.py")); K = importlib.util.module_from_spec(spec); spec.loader.exec_module(K)
spec = importlib.util.spec_from_file_location("reads", os.path.join(REPO, "core", "api", "reads.py")); R = importlib.util.module_from_spec(spec); spec.loader.exec_module(R)

su, app = fresh_db("core_owned_by"); w = World("core_owned_by", su, app); C = Checks()


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


OP = w.person(9901, "operator"); P = w.person(9902, "reader"); X = w.person(9903, "outsider")
LIM = {"list_nodes": 500, "find_scan": 1000, "find_sort_nodes": 1000, "get_bytes": 16777216}
def _int(q, k, lo, hi, default):
    v = (q.get(k) or [None])[0]
    return default if v in (None, "") else int(v)


class Counted:
    """the Type reads the application connection makes (its execute wrapped once)"""
    n = 0


_ex = app.execute
def _counted(sql, *a, **k):
    if sql is R.TYPE_HEADS: Counted.n += 1
    return _ex(sql, *a, **k)
app.execute = _counted


R.S = types.SimpleNamespace(Fail=Fail, U=lambda x, what="id": str(x), SEE="SELECT core_may_see(%s)", tx=lambda caller: As(app, caller),
                            limit=LIM.__getitem__, automations=A, _int=_int, kind_of=int, KIND_NAMES={},
                            fit_items=lambda p, v, nxt, room, after, nkey=None: (v, nxt, 0, None), entry_bytes=lambda k, v: 0,
                            _flag=lambda q, k: (q.get(k) or [None])[0] == "1",
                            seedkeys=types.SimpleNamespace(sid=lambda key: K.key_id(OP, key)), vouches=lambda by: str(by) == OP, op_wrote=lambda by: str(by) == OP)
R.list_orders = lambda name: []
def find(caller, **q): return R.find(caller, {k: [v] for k, v in q.items()})
def search(caller, **q): return R.search(caller, {k: [v] for k, v in q.items()})
def marks(ans): return {r["id"]: r.get("owned_by", "absent") for r in ans["results"]}
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else json.dumps(body),))[0][0]
keyed = lambda who, key, body: str(w.run(who, "SELECT id FROM core_node_key(%s, %s)", (key, json.dumps(body)))[0][0])
share = lambda n: w.link(OP, P, n, SEE)                                   # the reader sees it; the outsider does not

ti = keyed(OP, "type:Issue", {"kind": "Type", "name": "Issue"}); share(ti)
C.add("0. the operator's Type at type:Issue sits at the id the server derives (seedkeys.key_id = core_key_id)", ti == K.key_id(OP, "type:Issue"), ti)
to = keyed(P, "type:Draft", {"kind": "Type", "name": "Draft"})
tv = keyed(OP, "type:Job", {"kind": "Type", "name": "Job"}); share(tv); w.link(OP, P, tv, CHANGE)
rv = w.one("SELECT rev FROM node WHERE id = %s", (tv,))
w.run(P, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (json.dumps({"kind": "Type", "name": "Job", "edited": True}), rv + 1, tv))
tn = keyed(OP, "type:Named", {"kind": "Type", "name": "Other"}); share(tn)
th = keyed(OP, "type:Secret", {"kind": "Type", "name": "Secret"})                      # the operator's alone

iss = mk(P, {"kind": "Issue", "title": "owned zebra"}); drf = mk(P, {"kind": "Draft", "title": "draft zebra"})
job = mk(P, {"kind": "Job", "title": "job zebra"}); oth = mk(P, {"kind": "Named", "title": "named zebra"})
pkg = mk(P, {"kind": "Package", "title": "stale zebra"}); iss2 = mk(P, {"kind": "Issue", "title": "second zebra"})
grp = mk(P, {"kind": "Collection", "title": "core zebra"}); raw = mk(P, "plain zebra text"); bare = mk(P, {"title": "kindless zebra"})
sec = mk(P, {"kind": "Secret", "title": "secret zebra"}); w.link(P, X, sec, SEE)

f = marks(find(P, q="zebra")); s = marks(search(P, q="zebra")); o = marks(find(P, q="zebra", order="at"))
C.add("1. a kind the operator's vouched Type owns: owned_by is the Type's id, on find, ordered find and search",
      f[iss] == f[iss2] == o[iss] == s[iss] == ti, (f[iss], o[iss], s[iss]))
C.add("...the kind filter answers the same mark", marks(find(P, kind="Issue"))[iss] == ti)
C.add("2. a kind no Type declares (Package): null", f[pkg] is None and s[pkg] is None, f[pkg])
C.add("...a Type at the reader's own key owns nothing: null", f[drf] is None, f[drf])
C.add("...a Type whose current revision the operator did not write (not vouched) owns nothing: null", f[job] is None, f[job])
C.add("...a Type at type:Named that names another kind owns nothing: null", f[oth] is None, f[oth])
C.add("3. the core's own kinds answer core", f[grp] == "core" and s[grp] == "core", f[grp])
C.add("...a record with no kind (not JSON; no kind field) carries no owned_by", f[raw] == "absent" and f[bare] == "absent" and s[raw] == "absent", (f[raw], f[bare]))
fx = marks(find(X, q="zebra"))
C.add("4. a Type the caller may not see owns nothing for it: Secret is null to the outsider", fx == {sec: None}, fx)
w.link(OP, X, th, SEE)
C.add("...once the Type is granted to it, its id shows", marks(find(X, q="zebra"))[sec] == th)
Counted.n = 0; a = find(P, q="zebra", lim="200")
C.add("5. one Type read per call for %d results of %d kinds, never one per result" % (len(a["results"]), len({r.get("kind") for r in a["results"]})),
      Counted.n == 1 and len(a["results"]) >= 10, Counted.n)
Counted.n = 0; find(P, q="nothingmatchesthis")
C.add("...an empty answer reads no Type", Counted.n == 0, Counted.n)
su.close(); app.close()
finish("73_owned_by", C, "owned_by: the operator's vouched Type owns its kind (its id), any other kind null, the core's kinds core; no Type the caller may not see; one read a call",
       {"results": len(a["results"])},
       "reads.find and reads.search loaded by path with server helpers stood in; vouches = the operator alone; core_app through the walls")

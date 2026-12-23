"""find's result bodies (REST /v1/find and the tool door's find, one function): core/api/reads.py's find loaded by path (as 55_find.py
does) and run against core_find as core_app, with the server's helpers stood in by S below (_int and _list as the server's: a number
out of range is 400, a list is repeated or comma-separated).
1. With no body_bytes a long body is cut to its first FIND_BODY characters (find's old cut) and its result carries left_out [{name:
   body, bytes}], bytes the body's stored size; a body that fits comes whole and carries no left_out, and a 150-character Cyrillic
   body (over 200 bytes) is whole too. With body_bytes, a body of many-byte characters is cut on a character edge.
2. fields: only those top-level fields of a JSON object body, whole when they fit (no left_out); a picked field past the room is cut
   and marked with the picked object's bytes; a body fields cannot pick from (not a JSON object) answers no body and left_out with
   the stored bytes.
3. body_bytes raises the room: the same long body comes whole at body_bytes = its size, and at the cap (get_bytes); above the cap and
   below 1, 400."""
import importlib.util, json, os, sys, types
from lib import *
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))   # automations.py imports its neighbours

AUTO = os.path.join(REPO, "core", "api", "automations.py")
spec = importlib.util.spec_from_file_location("automations", AUTO); A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)
spec = importlib.util.spec_from_file_location("reads", os.path.join(REPO, "core", "api", "reads.py")); R = importlib.util.module_from_spec(spec); spec.loader.exec_module(R)

su, app = fresh_db("core_find_body"); w = World("core_find_body", su, app); C = Checks()


class Fail(Exception):
    def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


LIM = {"list_nodes": 500, "find_scan": 1000, "find_sort_nodes": 1000, "get_bytes": 4096}
def _int(q, k, lo, hi, default):
    v = (q.get(k) or [None])[0]
    if v in (None, ""): return default
    v = int(v)
    if not lo <= v <= hi: raise Fail(400, "%s must be %d..%d" % (k, lo, hi))
    return v
def _list(q, k):
    return list(dict.fromkeys(x for s in q.get(k, []) for x in str(s).split(",") if x))
R.S = types.SimpleNamespace(Fail=Fail, U=lambda x, what="id": str(x), SEE="SELECT core_may_see(%s)", tx=lambda caller: As(app, caller),
                            limit=LIM.__getitem__, automations=A, _int=_int, _list=_list, kind_of=int, KIND_NAMES={},
                            fit_items=lambda p, v, nxt, room, after, nkey=None: (v, nxt, 0, None), entry_bytes=lambda k, v: 0,
                            _flag=lambda q, k: (q.get(k) or [None])[0] == "1",
                            seedkeys=types.SimpleNamespace(sid=lambda key: "00000000-0000-0000-0000-000000000000"), vouches=lambda by: False, op_wrote=lambda by: False)
R.list_orders = lambda name: []
def find(caller, **q): return R.find(caller, {k: v if isinstance(v, list) else [v] for k, v in q.items()})
def one(caller, nid, **q):
    got = [r for r in find(caller, kind="Item", lim="500", **q)["results"] if r["id"] == nid]
    return got[0] if got else None
def refused(fn):
    try: fn(); return None
    except Fail as e: return e.status
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else json.dumps(body),))[0][0]
size = lambda s: len(s.encode())

P = w.person(9951, "reader")
LONG = json.dumps({"kind": "Item", "name": "long", "text": "x" * 3000})
SHORT = json.dumps({"kind": "Item", "name": "short"})
WIDE = json.dumps({"kind": "Item", "name": "wide", "text": "\u00e9" * 400}, ensure_ascii=False)   # two bytes a character
CYR = json.dumps({"kind": "Item", "text": ""}, ensure_ascii=False)
CYR = CYR[:-2] + "\u0436" * (150 - len(CYR)) + CYR[-2:]                                        # 150 characters, two bytes each in the text
long_id, short_id, wide_id, cyr_id = mk(P, LONG), mk(P, SHORT), mk(P, WIDE), mk(P, CYR)
plain_id = mk(P, "not json " * 100)

# 1. the default room
r = one(P, long_id)
C.add("1. a long body is cut to FIND_BODY characters by default and marked left_out [{name: body, bytes: its stored size}]",
      r and r["body"] == LONG[:R.FIND_BODY] and r.get("left_out") == [{"name": "body", "bytes": size(LONG)}], r and (len(r["body"]), r.get("left_out")))
r = one(P, short_id)
C.add("1. a short body comes whole, with no left_out", r and r["body"] == SHORT and "left_out" not in r, r)
r = one(P, cyr_id)
C.add("1. a 150-character Cyrillic body (%d bytes) is whole by default, with no left_out" % size(CYR),
      len(CYR) == 150 and size(CYR) > R.FIND_BODY and r and r["body"] == CYR and "left_out" not in r, r and (len(r["body"]), r.get("left_out")))
r = one(P, wide_id)
C.add("1. a body of two-byte characters past FIND_BODY characters is cut to them by default and marked",
      r and r["body"] == WIDE[:R.FIND_BODY] and r.get("left_out") == [{"name": "body", "bytes": size(WIDE)}], r and (len(r["body"]), r.get("left_out")))
r = one(P, wide_id, body_bytes="201")
C.add("1. body_bytes 201 on two-byte characters: cut on a character edge, within the room, and marked",
      r and size(r["body"]) <= 201 and WIDE.startswith(r["body"]) and size(r["body"]) >= 200
      and r.get("left_out") == [{"name": "body", "bytes": size(WIDE)}], r and (size(r["body"]), r.get("left_out")))

# 2. fields
r = one(P, long_id, fields="kind,name")
C.add("2. fields picks those top-level fields, whole, with no left_out",
      r and json.loads(r["body"]) == {"kind": "Item", "name": "long"} and "left_out" not in r, r)
r = one(P, long_id, fields=["name", "kind"])
C.add("2. fields repeated reads as comma-separated", r and json.loads(r["body"]) == {"kind": "Item", "name": "long"}, r)
r = one(P, long_id, fields="text")
C.add("2. a picked field past the room is cut and marked with the picked object's bytes",
      r and len(r["body"]) == R.FIND_BODY and r["body"].startswith('{"text": "xxx') and r.get("left_out", [{}])[0].get("name") == "body"
      and r["left_out"][0]["bytes"] > 3000, r and (len(r["body"]), r.get("left_out")))
r = one(P, long_id, fields="nothere")
C.add("2. fields naming no field of the body answers {} and no left_out", r and json.loads(r["body"]) == {} and "left_out" not in r, r)
plain = [x for x in find(P, lim="500", fields="text")["results"] if x["id"] == plain_id]
C.add("2. a body fields cannot pick from (not JSON) answers no body and left_out with its stored bytes",
      plain and plain[0]["body"] is None and plain[0].get("left_out") == [{"name": "body", "bytes": size("not json " * 100)}], plain)

# 3. body_bytes
r = one(P, long_id, body_bytes=str(size(LONG)))
C.add("3. body_bytes at the body's size: whole, no left_out", r and r["body"] == LONG and "left_out" not in r, r and len(r["body"]))
r = one(P, long_id, body_bytes=str(size(LONG) - 1))
C.add("3. body_bytes one under its size: cut by one byte and marked", r and r["body"] == LONG[:-1] and r.get("left_out"), r and len(r["body"]))
r = one(P, long_id, body_bytes=str(LIM["get_bytes"]))
C.add("3. body_bytes at the cap (get_bytes): whole", r and r["body"] == LONG and "left_out" not in r, r and len(r["body"]))
C.add("3. body_bytes above the cap: 400", refused(lambda: find(P, body_bytes=str(LIM["get_bytes"] + 1))) == 400)
C.add("3. body_bytes 0: 400", refused(lambda: find(P, body_bytes="0")) == 400)
r = one(P, short_id, body_bytes="1000")
C.add("3. a short body under a raised room: whole, no left_out", r and r["body"] == SHORT and "left_out" not in r, r)

su.close(); app.close()
finish("90_find_body", C, "find's result bodies: cut to FIND_BODY characters by default, or body_bytes bytes (at most get_bytes), and marked left_out; fields picks; short bodies whole and unmarked",
       {"nodes": 5}, "reads.find loaded by path with server helpers stood in; core_app through the walls")

"""get's pieces and bytes (core/api/server.py: fit, fit_items, fit_body, text_from, key_ids), loaded from server.py by ast as
reading/links_of_a_record.py and 18_whoami_space.py load its statements, run over node answers read as core_app from a fresh database: bodies, facts
and links of every size class.
1. Bound: for every room from 1 byte to 16 MiB, answer_bytes(the answer without left_out) <= max_bytes whenever the head fits; when it
   does not, the answer is the head plus left_out.
2. Reading on: a list cut at every room, read on through its own cursor, returns every item once, in order; an item larger than the
   room together with its cursor is passed by its skip cursor.
3. Body: fields answers those fields whole; a body over the room answers fields_bytes, each the bytes of the body with that field
   alone; body_from slices join to the field (at 40,000, the tool door's room). With COPY_DSN set, the same over a copy's text fields
   above 35,000 bytes.
4. No cut: with every piece and a room above the answer, the answer equals the input field for field and in order.
5. Keys: key_ids equals core_key_id and core_space_key_id as the database computes them, for of=me, operator, an identity's id, space."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys as records_keys
from core.api.records import life
from core.api.records import kinds
from core.api.records import nodes
from core.api.request import errors
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import ast, json, os, random, sys, types
from lib import *
from api_text import api_text

WANT_F = ("answer_bytes", "entry_bytes", "fit", "fit_items", "fit_body", "text_from", "key_ids")
WANT_C = ("KINDS", "HEAD", "PIECES", "NEXT")
tree = ast.parse(api_text("request", "records"))
mod = ast.Module(body=[n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in WANT_F) or
                       (isinstance(n, ast.Assign) and len(n.targets) == 1 and getattr(n.targets[0], "id", None) in WANT_C)], type_ignores=[])


Fail = errors.Fail


ns = {"json": json, "Fail": Fail, "errors": errors, "nodes": nodes, "kinds": kinds, "key_id": records_keys.key_id, "space_key_id": records_keys.space_key_id, "OPERATOR": records_keys.OPERATOR, "transaction": types.SimpleNamespace(tx=lambda caller: As(app, caller), U=lambda x, what="id": str(x)), "records_keys": records_keys, "U": lambda x, what="id": str(x)}
exec(compile(mod, "core/api", "exec"), ns)
assert all(f in ns for f in WANT_F + WANT_C), [f for f in WANT_F + WANT_C if f not in ns]
F = type("F", (), {k: staticmethod(ns[k]) if callable(ns[k]) else ns[k] for k in WANT_F + WANT_C})

su, app = fresh_db("core_get_pieces"); w = World("core_get_pieces", su, app); C = Checks(); r = random.Random(1205)
import psycopg
ns.update(tx=lambda caller: As(app, caller), psycopg=psycopg, db_fail=lambda e, caller: e)   # key_ids reads core_key_find as the caller; lib.As is the tests' caller-set transaction
P = w.person(9901, "owner"); G = w.run(P, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Group"}),))[0][0]
mk = lambda body: w.run(P, "SELECT core_node_new(%s)::text", (body,))[0][0]
SIZES = {"tiny": ("x", 0, 0), "small": (json.dumps({"kind": "Item", "t": "a" * 900, "n": 1}), 5, 20),
         "large": (json.dumps({"kind": "Item", "t": "b" * 100000, "u": "c" * 3000, "n": 2}), 200, 1000),
         "huge": (json.dumps({"kind": "Item", "t": "é" * 1100000, "u": "d" * 50}), 50, 300), "text": ("plain " * 20000, 3, 3)}
answers = {}
for name, (body, nf, nl) in SIZES.items():
    n = mk(body)
    for i in range(nf): w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (n, json.dumps({"kind": "note", "i": i, "t": "f" * r.randint(1, 3000)}), "test"))
    for i in range(nl): w.link(P, n, mk(json.dumps({"kind": "Item", "e": i})), 100 + i % 3)
    with As(app, P) as c:
        h = c.execute("SELECT id::text, rev, by::text, at FROM node WHERE id = %s", (n,)).fetchone()
        facts = [{"id": i, "body": b, "source": s, "by": str(y), "at": a} for i, b, s, y, a in
                 c.execute("SELECT id, body, source, by, at FROM fact WHERE node = %s ORDER BY id DESC", (n,)).fetchall()]
        links = [{"id": str(i), "kind": k, "dir": d} for i, k, d, *_ in
                 c.execute("SELECT * FROM core_link_list(%s, NULL, NULL, NULL, NULL, NULL, 1000, false)", (n,)).fetchall()]
        now = life.now_of(c, [n]).get(str(n))
    answers[name] = {"id": h[0], "rev": h[1], "by": h[2], "at": h[3], "can_change": True, "vouched": False, "ended": None, "now": now, "body": body, "meter": [],
                     "filed_in": [], "facts": facts, "facts_next": None, "links": links, "links_next": None, "grants": [], "grants_next": None}
ALLP = set(F.PIECES)
rooms = sorted({1, 50, 120, 300, 16 << 20} | {int(2 ** (x / 4)) for x in range(4, 97)})
bad1 = []; cut = 0
for name, d in answers.items():
    head = F.answer_bytes({k: d[k] for k in F.HEAD})
    for room in rooms:
        out = F.fit(d, ALLP, [], 0, room)
        rest = {k: v for k, v in out.items() if k != "left_out"}
        cut += "left_out" in out
        if head <= room and F.answer_bytes(rest) > room: bad1.append((name, room, F.answer_bytes(rest)))
        if head > room and (set(rest) - set(F.HEAD) or "left_out" not in out): bad1.append((name, room, "head"))
C.add("1. bound: %d rooms from 1 byte to 16 MiB x %d answers: the answer without left_out is within max_bytes when the head fits, else head plus left_out"
      % (len(rooms), len(answers)), not bad1, "%d cut answers; wrong: %s" % (cut, bad1[:3]))

def read_on(p, v, room):
    after = F.NEXT[p]; keys = [after(x) for x in v]; got, skipped, rest, guard = [], [], list(v), 0
    while rest and guard < 100000:
        guard += 1
        items, cur, used, e = F.fit_items(p, rest, None, room, after)
        if items is None:
            if not e or "next" not in e: return None
            skipped.append(rest[0]); rest = v[keys.index(e["next"]) + 1:]; continue
        got += items
        if len(items) == len(rest): rest = []
        else: rest = v[keys.index(cur) + 1:]
    return got, skipped
bad2 = []; pages = 0
for name, d in answers.items():
    for p in ("facts", "links"):
        v = d[p]
        if not v: continue
        for room in [x for x in rooms if x >= 60][:40]:
            res = read_on(p, v, room)
            if res is None: bad2.append((name, p, room, "stuck")); continue
            got, skipped = res; pages += 1
            merged = [x for x in v if x in got or x in skipped]
            if merged != v or len(got) + len(skipped) != len(v) or any(F.entry_bytes(p, [x]) + F.entry_bytes(p + "_next", F.NEXT[p](x)) <= room for x in skipped): bad2.append((name, p, room))
C.add("2. reading on: every list cut at every room and read on through its cursor returns every item once, in order; only an item that with its cursor passes the room is passed",
      not bad2 and pages > 50, "%d reads; wrong: %s" % (pages, bad2[:3]))

big = answers["huge"]["body"]; o = json.loads(big)
whole, e = F.fit_body(big, ["u", "kind"], 0, 1 << 24)
C.add("3. body: fields answers those fields whole", whole == {"body": json.dumps({"u": o["u"], "kind": o["kind"]}, separators=(",", ":"))} and e is None)
got, e = F.fit_body(big, [], 0, 5000)
C.add("...a body over the room answers fields_bytes, each the bytes of the body with that field alone",
      got.get("fields_bytes") == {k: F.answer_bytes(json.dumps({k: x}, separators=(",", ":"))) for k, x in o.items()} and e["name"] == "body")
def slices(field, text, room):
    parts, start, n = [], 0, 0
    while True:
        got, e = F.fit_body(json.dumps({field: text}), [field], start, room); n += 1
        if "body" not in got: return None, n
        parts.append(json.loads(got["body"])[field]); assert F.entry_bytes("body", got["body"]) <= room
        if "body_next" not in got: return "".join(parts), n
        start = got["body_next"]
ok3 = True; ncalls = 0
for field, text in (("t", o["t"]), ("u", "z" * 35001), ("t", answers["large"]["body"])):
    j, n = slices(field, text, 40000); ok3 &= j == text; ncalls += n
copied = 0
if os.environ.get("COPY_DSN"):
    import psycopg
    with psycopg.connect(os.environ["COPY_DSN"]) as cp:
        cp.execute("SET statement_timeout = '60s'")
        for (b,) in cp.execute("SELECT body FROM node WHERE length(body) > 35000 AND left(body, 1) = '{' LIMIT 500"):
            try: oo = json.loads(b)
            except ValueError: continue
            for k, x in (oo.items() if isinstance(oo, dict) else ()):
                if isinstance(x, str) and len(x.encode()) > 35000:
                    j, n = slices(k, x, 40000); ok3 &= j == x; copied += 1
C.add("...body_from slices at 40,000 join to the field (2.2 MB of two-byte characters, a 35,001-byte field, a 100,000-character one%s)" %
      (", and %d copy fields" % copied if copied else "; the copy was not read: COPY_DSN unset"), ok3, "%d slices" % ncalls)

bad4 = [n for n, d in answers.items() if list(F.fit(d, ALLP, [], 0, F.answer_bytes(d) + 1000).items()) != list(d.items())]
C.add("4. no cut: with every piece and a room above the answer, the answer equals the input field for field and in order", not bad4, bad4)

keys = ["a", "page:home", "x" * 200, "é/ü"]
def db_key(who, k):
    with As(app, who) as c: return str(c.execute("SELECT core_key_id(%s)", (k,)).fetchone()[0])
def db_space(g, k):
    with As(app, P) as c: return str(c.execute("SELECT core_space_key_id(%s, %s)", (g, k)).fetchone()[0])
ok5 = (F.key_ids(P, keys) == [db_key(P, k) for k in keys] and F.key_ids(P, keys, of="me") == [db_key(P, k) for k in keys]
       and F.key_ids(P, keys, of="operator") == [db_key(records_keys.OPERATOR, k) for k in keys]
       and F.key_ids(P, keys, of=G) == [db_key(G, k) for k in keys] and F.key_ids(P, keys, space=G) == [db_space(G, k) for k in keys])
try: F.key_ids(P, keys, of="me", space=G); both = None
except Fail as e: both = e.status
C.add("5. keys: key_ids equals core_key_id and core_space_key_id for of=me, operator, an identity's id and space; of and space together is 400", ok5 and both == 400)
su.close(); app.close()
finish("57_get_pieces", C, "get's pieces: %d rooms x %d answers within max_bytes, every list read on whole, body slices join, no cut changes nothing, keys equal the core's" % (len(rooms), len(answers)),
       {"rooms": len(rooms), "answers": len(answers), "cut_answers": cut, "reads_on": pages, "slices": ncalls, "copy_fields": copied},
       "server.py functions loaded by ast; node answers built from core_app reads (facts, core_link_list); grants empty, meter empty; COPY_DSN unset unless named")

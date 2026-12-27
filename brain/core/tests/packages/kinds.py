"""packages/kinds.py · what a landed Kind declaration does to every write (core/sql/packages/kinds.sql;
shared/contracts/kind.v1). Kind/1 refuses fields it does not declare; Kind/2 in warn writes one shape.warn and goes on, in
refuse is 23514 with the codes; moves, links, landing, the natural key, the warn writer's walls, and the four web kinds."""
import json, os
from lib import *

w = World("core_shapes"); su = w.su; C = Checks()
run, act = w.run, w.act
J = json.dumps
A = w.person(1, J({"kind": "Person", "name": "A"}))
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))           # "all", made by A, so A lands on it
def mk(caller, body): return str(run(caller, "SELECT core_node_new(%s)", (J(body),))[0][0])
def scope(name): return mk(A, {"kind": "Collection", "name": name})
def setup(name, version, *decls):
    s = mk(A, {"kind": "Setup", "name": name, "version": version, "shape": "Setup/1"})
    for d in decls: w.link(A, mk(A, d), s, IN)
    return s
def land(sc, st): return act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (sc, st))
def put(sc, body):
    """a node of A's made, then moved into the scope (the `in` link is the write the scope's kinds judge)"""
    n = mk(A, body); r = act(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (n, sc)); return n, r
def edit(n, body):
    return act(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J(body), n))
def warns(n): return [x[0] for x in w.rows("SELECT body->'what' FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'shape.warn' ORDER BY id", (n,))]
K2 = lambda name, mode, fields, **kw: dict({"kind": "Kind", "name": name, "shape": "Kind/2", "mode": mode, "fields": fields}, **kw)

# 1 · Kind/1 unchanged
S1 = scope("s1"); assert land(S1, setup("one", 1, {"kind": "Kind", "name": "Old", "shape": "Kind/1", "fields": ["title"]})) == "done"
n, r = put(S1, {"kind": "Old", "title": "t", "extra": 1})
C.add("1 Kind/1: an undeclared field is refused with the Kind/1 text", r == "refused: kind Old: fields not declared for it in a scope this node is in: extra", r)
assert land(S1, setup("one", 2)) == "done"
n, r = put(S1, {"kind": "Old", "title": "t"})
C.add("1 Kind/1: a kind the newer setup drops is closed there", r.startswith("refused") and "frozen" in r, r)

# 2 · Kind/2 warn: one record a miss, and the write goes on
S2 = scope("s2"); assert land(S2, setup("two", 1, K2("Thing", "warn", {"title": {"type": "string", "max": 10}}))) == "done"
n, r = put(S2, {"kind": "Thing", "title": "x", "color": 1})
C.add("2 warn: the write goes on", r == "done", r)
C.add("2 warn: one shape.warn names the miss", warns(n) == [["field:color"]], warns(n))
C.add("2 warn: the same miss again writes none", edit(n, {"kind": "Thing", "title": "y", "color": 1}) == "done" and len(warns(n)) == 1, warns(n))
C.add("2 warn: a different miss writes one more", edit(n, {"kind": "Thing", "title": "much too long", "color": 1}) == "done"
      and warns(n) == [["field:color"], ["field:color", "max:title"]], warns(n))
f = w.rows("SELECT body, by FROM fact WHERE node = %s AND body->>'op' = 'shape.warn' ORDER BY id LIMIT 1", (n,))[0]
C.add("2 warn: the record names the setup and the kind, source core, by the caller", f[0]["kind"] == "Thing" and f[0]["setup"] and str(f[1]) == A, f)

# 3 · Kind/2 refuse: 23514 with the codes, each alone
S3 = scope("s3"); assert land(S3, setup("three", 1, K2("Box", "refuse", {"title": {"type": "string", "max": 5, "required": True},
                                                                        "size": {"type": "number"}, "tone": {"values": ["red", "blue"]}}))) == "done"
for what, body in (("type:size", {"title": "t", "size": "big"}), ("max:title", {"title": "longer"}),
                   ("value:tone", {"title": "t", "tone": "green"}), ("required:title", {"size": 1})):
    n, r = put(S3, dict(body, kind="Box"))
    C.add("3 refuse: %s alone" % what, r.startswith("refused") and "shape not met" in r and r.endswith(": " + what), r)
n, r = put(S3, {"kind": "Box", "title": "t", "size": 2, "tone": "red"})
C.add("3 refuse: a body that meets it is written", r == "done", r)

# 4 · moves, on "all" (so a create is judged too)
assert land(ALL, setup("four", 1, K2("Step", "refuse", {"stage": {"values": ["open", "doing", "done", "parked"]}, "label": {}},
                                     moves={"field": "stage", "start": ["open"], "to": {"doing": ["open"], "done": ["doing"]}, "any": ["parked"]}))) == "done"
def create(body): return act(A, "SELECT core_node_new(%s)", (J(body),))
C.add("4 a create with a start value", create({"kind": "Step", "stage": "open"}) == "seen")
C.add("4 a create with another value is refused", "move:stage" in create({"kind": "Step", "stage": "doing"}))
s = mk(A, {"kind": "Step", "label": "a"})
C.add("4 the field set for the first time is judged as a start", "move:stage" in edit(s, {"kind": "Step", "stage": "doing"}) and edit(s, {"kind": "Step", "stage": "open"}) == "done")
C.add("4 a listed move", edit(s, {"kind": "Step", "stage": "doing"}) == "done" and edit(s, {"kind": "Step", "stage": "done"}) == "done")
C.add("4 a move into any", edit(s, {"kind": "Step", "stage": "parked"}) == "done")
C.add("4 a move not listed is refused", "move:stage" in edit(s, {"kind": "Step", "stage": "done"}))
C.add("4 the same value is no move", edit(s, {"kind": "Step", "stage": "parked", "label": "b"}) == "done")

# 5 · links
S5 = scope("s5")
assert land(S5, setup("five", 1, K2("Linker", "refuse", {"title": {}}, links={"150": {"name": "points_at", "to": ["Item"]}}),
                      K2("Plain", "refuse", {"title": {}}))) == "done"
S5w = scope("s5w"); assert land(S5w, setup("five-w", 1, K2("Plain", "warn", {"title": {}}))) == "done"
src, _ = put(S5, {"kind": "Linker", "title": "l"}); it, other = mk(A, {"kind": "Item"}), mk(A, {"kind": "Other"})
L = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
C.add("5 a listed code to a listed kind", act(A, L, (src, it, 150)) == "done")
C.add("5 the same code to another kind is refused", "link 150 to a Other" in act(A, L, (src, other, 150)))
C.add("5 an unlisted code is refused", "link 151 to a Item" in act(A, L, (src, it, 151)))
C.add("5 codes below 100 and 110 are not judged", act(A, L, (src, it, 5)) == "done" and act(A, L, (src, it, 99)) == "done")
for sc, mode in ((S5, "refuse"), (S5w, "warn")):
    p, _ = put(sc, {"kind": "Plain", "title": "p"})
    C.add("5 a Kind/2 with no links takes any code from 100 to 999, %s mode, and no shape.warn" % mode,
          all(act(A, L, (p, it, k)) == "done" for k in (100, 160, 999)) and warns(p) == [], warns(p))

S5f, S5g = scope("s5f"), scope("s5g")
free = lambda mode: K2("Open", mode, {"title": {}}, links={"150": {"name": "points_at", "to": ["Item"]}}, other_links="free")
assert land(S5f, setup("five-free", 1, free("refuse"))) == "done" and land(S5g, setup("five-free-w", 1, free("warn"))) == "done"
o, _ = put(S5f, {"kind": "Open", "title": "o"}); g, _ = put(S5g, {"kind": "Open", "title": "g"})
C.add("5 other links free: a code that is not listed goes to any kind", act(A, L, (o, it, 151)) == "done" and act(A, L, (o, other, 160)) == "done")
r = act(A, L, (o, other, 150))
C.add("5 other links free: a listed code is still checked", "link 150 to a Other" in r and act(A, L, (o, it, 150)) == "done", r)
C.add("5 other links free, warn mode: a code that is not listed writes no shape.warn", act(A, L, (g, other, 151)) == "done" and warns(g) == [], warns(g))
C.add("5 other links free, warn mode: a listed code to another kind writes one", act(A, L, (g, other, 150)) == "done" and warns(g) == [["link:150>Other"]], warns(g))
for i, v in enumerate(("closed", True, None)):
    r = land(scope("s5x%d" % i), setup("five-x%d" % i, 1, dict(free("warn"), other_links=v)))
    C.add("5 other links are free or not there: %s is refused at landing" % J(v), "other_links is free" in r, r)

# 6 · landing
S6 = scope("s6")
r = land(S6, setup("six", 1, K2("Bad", "warn", ["title"])))
C.add("6 a Kind/2 with a bad shape is refused", "fields is an object" in r, r)
S6b = scope("s6b")
r = land(S6b, setup("six-b", 1, K2("Linker2", "warn", {"title": {}}, links={"150": {"name": "other_name"}})))
C.add("6 one name a code: two setups", "one name a code" in r, r)
r = land(S6b, setup("six-c", 1, K2("Ln1", "warn", {"t": {}}, links={"152": {"name": "a_name"}}), K2("Ln2", "warn", {"t": {}}, links={"152": {"name": "b_name"}})))
C.add("6 one name a code: one setup twice", "one name a code" in r, r)
r = land(S3, setup("other-setup", 1, K2("Box", "warn", {"title": {}})))
C.add("6 one setup a kind on a scope", "one setup a kind" in r, r)
S6d = scope("s6d"); assert land(S6d, setup("six-d", 1, K2("Crate", "warn", {"title": {"required": True}}))) == "done"
bad, _ = put(S6d, {"kind": "Crate"}); good, _ = put(S6d, {"kind": "Crate", "title": "t"})
r = land(S6d, setup("six-d", 2, K2("Crate", "refuse", {"title": {"required": True}})))
C.add("6 refuse on a scope with a node that misses is refused, with the count", "nodes in this scope miss it (1 you may see: {%s})" % bad in r, r)
C.add("6 then landed once the node is fixed", edit(bad, {"kind": "Crate", "title": "t"}) == "done"
      and land(S6d, setup("six-d", 2, K2("Crate", "refuse", {"title": {"required": True}}))) == "done")
mode = lambda sc, k: w.one("SELECT mode FROM landed_kind WHERE scope = %s AND kname = %s", (sc, k))
C.add("6 the mode moved with the newer setup", mode(S6d, "Crate") == "refuse")
r = land(S6d, setup("six-d", 2, K2("Crate", "warn", {"title": {}})))
C.add("6 and only with a newer one", "forward only" in r and mode(S6d, "Crate") == "refuse", r)

# 8 · the warn writer
for fn in ("core_shape_warn(%s::uuid, %s::uuid, 'Thing', '{x}')", "b2_warn(%s::uuid, %s::uuid, 'Thing', '{x}')"):
    r = act(A, "SELECT " + fn, (A, A))
    C.add("8 core_app may not call %s" % fn.split("(")[0], r.startswith("refused") and "permission denied" in r, r)
r = act(A, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'core')", (A, J({"op": "shape.warn", "setup": A, "kind": "Thing", "what": ["x"]})))
C.add("8 a shape.warn with source core from core_app is refused (fact_source_guard)", r.startswith("refused") and 'source "core"' in r, r)

# 9 · the four kinds a web page is served from, declared here in warn as a package may: a write of each under a landed setup
#     writes one shape.warn and goes on
web = [K2("WebHost", "warn", {"owner": {"type": "string"}, "paths": {"type": "string"}}),
       K2("PathMap", "warn", {"name": {"type": "string"}, "content_type": {"type": "string"}, "content": {"type": "string"}}),
       K2("WebFile", "warn", {"name": {"type": "string"}, "content_type": {"type": "string"}, "content": {"type": "string"}}),
       K2("ShellFile", "warn", {"name": {"type": "string"}, "content_type": {"type": "string"}, "content": {"type": "string"}})]
S9 = scope("s9")
C.add("9 a setup carrying the four lands", land(S9, setup("web", 1, *web)) == "done")
for d in web:
    n, r = put(S9, {"kind": d["name"], "zz_undeclared": 1})
    C.add("9 %s: the write goes on with one shape.warn" % d["name"], r == "done" and warns(n) == [["field:zz_undeclared"]], (r, warns(n)))

# 7 · the natural key (core_node_key hands the key over in core.key; core_key_alias writes the core key.alias record)
assert land(ALL, setup("seven", 1, K2("Keyed", "refuse", {"code": {"type": "string"}}, key={"field": "code", "prefix": "keyed:"}))) == "done"
def keyed(key, code_): return act(A, "SELECT id FROM core_node_key(%s, %s)", (key, J({"kind": "Keyed", "code": code_})))
C.add("7 made under the right key", keyed("keyed:a1", "a1") == "seen")
C.add("7 made under another key is refused", "key:code" in keyed("keyed:zz", "a2"))
C.add("7 made with no key is refused", "key:code" in create({"kind": "Keyed", "code": "a3"}))
k1 = w.one("SELECT core_key_id_of(%s::uuid, 'keyed:a1')", (A,))
C.add("7 an edit of the field is refused until the new key names the node", "key:code" in edit(k1, {"kind": "Keyed", "code": "a4"}))
r = act(A, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'a-caller')", (k1, J({"op": "key.alias", "key": "keyed:a4"})))
C.add("7 a key.alias fact with another source does not count", r == "done" and "key:code" in edit(k1, {"kind": "Keyed", "code": "a4"}), r)
C.add("7 a core key.alias makes the edit pass", act(A, "SELECT core_key_alias(NULL, 'keyed:a4', %s)", (k1,)) == "seen"
      and edit(k1, {"kind": "Keyed", "code": "a4"}) == "done")

finish("kinds", C, "what a landed Kind declaration does to every write; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "plain SQL by core_app with the caller in core.caller; the stand's superuser reads records and landed_kind for comparison only")

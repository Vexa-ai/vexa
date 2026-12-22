"""core/tests/83_key_sweep.py: making a node at a group's key (core_node_space_key) no longer re-checks every link its maker ever wrote
(link_sweep, 27-filing.sql), and no link that should be swept survives. The mark core.key_made is a hint only: set by hand around any
other delete, the sweep still runs wherever the delete can end a route."""
import json, time
from lib import *

w = World("core_key_sweep"); C = Checks(); J = json.dumps
A, B, X, Y, Z = (w.person(9950 + i, "person %d" % i) for i in range(5))
new = lambda who, kind, **k: w.run(who, "SELECT core_node_new(%s)::text", (J(dict(k, kind=kind)),))[0][0]
has = lambda s, d, k: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k)) == 1
stale = lambda: set(w.rows("SELECT writer::text, node::text FROM core_filing_stale()"))
key = lambda who, g, k: w.run(who, "SELECT id::text, created FROM core_node_space_key(%s, %s, %s)", (g, k, J({"kind": "Record"})))[0]
G = new(A, "Group"); w.link(A, G, G, SEE); w.join(A, X, G); w.join(A, Y, G)
def forged(who, n, sql, p):
    """the delete with core.key_made set by the caller itself to n, as core_app could"""
    with As(w.app, who) as c:
        c.execute("SELECT set_config('core.key_made', %s, true)", (str(n),)); c.execute(sql, p)
DROP = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3"

# 1 the make itself: the links written, the sweep's own answer, the time
ids = [r[0] for r in w.run(A, "SELECT core_node_new(b)::text FROM unnest(%s::text[]) b", ([J({"kind": "Card", "i": i}) for i in range(1500)],))]
w.must(A, "INSERT INTO link (src, dst, kind) SELECT %s, d, 3 FROM unnest(%s::uuid[]) d", (G, ids))
t0 = time.perf_counter(); k0 = key(Y, G, "before")[0]; base = (time.perf_counter() - t0) * 1000       # Y wrote no link
w.must(X, "INSERT INTO link (src, dst, kind) SELECT %s, d, 2 FROM unnest(%s::uuid[]) d", (X, ids))
s0, n0 = stale(), w.one("SELECT count(*) FROM link WHERE by = %s", (X,))
ms = []
for i in range(5): t0 = time.perf_counter(); r = key(X, G, "k%d" % i); ms.append((time.perf_counter() - t0) * 1000); assert r[1]
ks = [w.one("SELECT core_space_key_id(%s, %s)::text", (G, "k%d" % i)) for i in range(5)]
C.add("1 a maker who wrote 1,500 links makes a node at the group's key in %.0f ms (a maker of none: %.0f ms)" % (sorted(ms)[2], base), sorted(ms)[2] < 3 * base + 40, ms)
C.add("1 each node has the group's change, the maker as its creator, and no change of the maker's own",
      all(has(G, k, CHANGE) and not has(X, k, CHANGE) and w.one("SELECT holder::text FROM core_creator WHERE node = %s", (k,)) == X for k in ks))
C.add("1 the maker's other links are all there, and what is stale is what was", stale() == s0 and w.one("SELECT count(*) FROM link WHERE by = %s", (X,)) == n0 + 5, len(s0))
C.add("1 the mark is empty after the make", w.run(X, "SELECT id, coalesce(current_setting('core.key_made', true), '') FROM core_node_space_key(%s, 'k9', '{}')", (G,))[0][1] == "")

# 2 the sweep after it, in the same transaction and later: a route really lost is swept
P = new(A, "Note"); w.link(A, X, P, CHANGE); w.link(X, Z, P, SEE)
with As(w.app, X) as c:
    c.execute("SELECT * FROM core_node_space_key(%s, 'same', '{}')", (G,)); c.execute(DROP, (X, P))
C.add("2 in one transaction: make at the key, then give up a real grant: the see X passed on is swept", not has(Z, P, SEE))
w.link(Y, Z, ks[0], SEE); w.link(X, Z, ids[0], SEE)
w.must(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (Y, G))
C.add("2 a member removed from the group: the grant it wrote on a node at the key is swept", not has(Z, ks[0], SEE))
w.must(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (X, G))
C.add("2 the maker removed: what it passed on of others' nodes is swept (its 1,500 sees too), and it may not edit the node it made",
      not has(Z, ids[0], SEE) and w.one("SELECT count(*) FROM link WHERE by = %s AND kind = 2", (X,)) == 0 and w.act(X, "UPDATE node SET body = '{}' WHERE id = %s", (ks[1],)) != "done")

# 3 the mark forged by the caller: every case where the delete ends a route still sweeps
P = new(A, "Note"); w.link(A, B, P, CHANGE); w.link(B, Z, P, SEE)
forged(B, P, DROP, (B, P)); C.add("3 forged, not the node's maker: swept", not has(Z, P, SEE))
D = new(B, "Collection"); w.link(B, A, D, CHANGE); N = new(A, "Note"); w.link(A, N, D, IN); w.link(B, Z, N, SEE)
forged(B, D, DROP, (B, D)); C.add("3 forged, the node holds another: the see B passed on of what is in it is swept", not has(Z, N, SEE))
D = new(B, "Collection"); w.link(B, A, D, CHANGE); E = new(A, "Collection"); w.link(A, E, D, IN); N = new(A, "Note"); w.link(A, N, E, IN); w.link(B, Z, N, SEE)
forged(B, D, DROP, (B, D)); C.add("3 ...and two levels down", not has(Z, N, SEE))
H = new(A, "Group"); w.link(A, H, H, SEE); w.join(A, B, H)                                # a group as the caller, B its member
N = w.run(H, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]; w.link(H, A, N, CHANGE); w.link(B, Z, N, SEE)
forged(H, N, DROP, (H, N)); C.add("3 forged, a member of the one losing change wrote a grant on it: swept", not has(Z, N, SEE))
N = w.run(H, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]; w.link(H, A, N, CHANGE); BC = new(B, "Collection"); w.link(B, N, BC, IN)
forged(H, N, DROP, (H, N)); C.add("3 ...or filed it in its own collection: swept", not has(N, BC, IN))
w2 = new(A, "Note"); w.link(A, B, w2, CHANGE); w.link(B, Z, w2, SEE)
forged(B, new(B, "Note"), DROP, (B, w2)); C.add("3 the mark names another node: swept", not has(Z, w2, SEE))
w3 = new(A, "Note"); w.link(A, B, w3, CHANGE); w.link(B, Z, w3, SEE)
w.must(B, DROP, (B, w3)); C.add("3 no mark: swept as ever", not has(Z, w3, SEE))
C.add("4 nothing stale is left that was not there", stale() == s0, len(stale()))
finish("83_key_sweep", C, "a node made at a group's key costs no sweep of its maker's links, and every route that ends is still swept")

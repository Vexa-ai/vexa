"""A find beside records that wait for their words (search_pending) says what it says once the words are written, and does not split a body.
  1 kinds, words, both, both directions, several callers: the same before and after the drain, by core_find and by core_find_sorted;
  2 words at the ends of a body, in capitals, beside signs, not ASCII, part of a longer word; kinds that are no string, or none, or too long;
  3 a long record that waits: a list by kind does not read it, and a search by words does not split it."""
import json, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

w = World("core_waiting_words"); C = Checks(); J = json.dumps
A, B, N = (w.person(9850 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("anna", "bert", "nobody")))
def queue_on(): w.su.execute("INSERT INTO search_drain_at (at) VALUES (now()) ON CONFLICT (one) DO UPDATE SET at = now()")
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else J(body),))[0][0]
waiting = lambda: w.one("SELECT count(*) FROM search_pending")
queue_on()
BODIES = [J({"kind": "Note", "text": t}, ensure_ascii=False) for t in ("Alpha beta", "alphabet", "x-ALPHA", "alpha_beta", "\u00c9t\u00e9 alpha", "\u00e9t\u00e9s", "beta,alpha;", "a" * 101 + " beta", "")]
BODIES += ["alpha first", "last alpha", "alpha", "", "{not json, alpha", '["alpha", 5]', '{"kind": 5, "t": "alpha"}', '{"kind": "5", "t": "alpha"}', '{"kind": true, "t": "beta"}', '{"kind": "true"}',
           '{"kind": ["Note"]}', '{"kind": {"a": 1}}', '{"kind": null}', '{"kind": ""}', '{"t": "alpha"}', J({"kind": "k" * 94}), J({"kind": "k" * 95}), '{"kind": "-x", "t": "beta"}', '{"kind": "Note", "u": "\\ud83d\\ude00 beta"}']
made = [new(A, b) for b in BODIES]
for n in made[::2]: w.link(A, B, n, SEE)
KINDS = (None, "Note", "note", "5", "true", '["Note"]', '{"a": 1}', "", "k" * 94, "k" * 95, "-x", "#all", "Person")
WORDS = (None, "alpha", "ALPHA beta", "alph", "\u00e9t\u00e9", "\u00e9t\u00e9s", "beta", "a" * 100, "a" * 101, "ud83d", "kind", "alpha nosuch", "_", "5", "alpha_beta")
def find(who, k, ws, up): return [tuple(r) for r in w.run(who, "SELECT id::text, seq FROM core_find(%s, %s, NULL, NULL, NULL, NULL, NULL, NULL, %s, 100, 1000)", (k, ws, up))]
def order(who, k, ws, up): return [tuple(r) for r in w.run(who, "SELECT id::text, seq FROM core_find_sorted(%s, %s, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, %s, 100, 1000)", (k, ws, up))]
def answers(): return {(f.__name__, who, k, ws, up): f(who, k, ws, up) for f in (find, order) for who in (A, B, N) for k in KINDS for ws in WORDS for up in (True, False)}
n0 = waiting(); before = answers(); still = waiting()
w.run(None, "SELECT * FROM core_search_drain(5000, 20000)"); left = waiting(); after = answers()
bad = [(k[0], k[2], k[3], len(before[k]), len(after[k])) for k in before if before[k] != after[k]]
C.add("1, 2 %d finds: the same while the words wait and once they are written" % len(before), n0 >= len(made) and still == n0 and left == 0 and not bad, (n0, still, left, len(bad), bad[:8]))
C.add("1, 2 and they are no empty lists", sum(1 for v in after.values() if v) > 100 and len(find(A, "Note", None, True)) > 5 and len(find(A, None, "alpha", True)) > 5 and find(N, "Note", None, True) == [], sum(1 for v in after.values() if v))
C.add("2 a kind that is no string is no kind", [len(find(A, k, None, True)) for k in ("5", "true", '["Note"]', '{"a": 1}')] == [1, 1, 0, 0])

queue_on()
long = [new(A, J({"kind": "Parcel", "text": " ".join("w%d-%d" % (i * 7919 % 60000, i) for i in range(200000))})) for _ in range(3)]
C.add("3 three long records wait", waiting() >= 3 and w.one("SELECT min(length(body)) FROM node WHERE id = ANY (%s::uuid[])", (long,)) > 2000000)
def ms(f, *a):
    best = 1e9
    for _ in range(3): t = time.monotonic(); f(*a); best = min(best, (time.monotonic() - t) * 1000)
    return round(best, 1)
split = ms(lambda: w.one("SELECT cardinality(core_index_terms(body)) FROM node WHERE id = %s", (long[0],)))
kind = [ms(f, A, k, None, False) for f in (find, order) for k in ("Note", "Parcel")]; word = [ms(f, A, "Parcel", "w77", False) for f in (find, order)]
C.add("3 a list by kind takes less than a tenth of splitting one of them", max(kind) < split / 10, {"split one, ms": split, "lists, ms": kind})
C.add("3 a search by a word takes less than splitting the three", max(word) < 3 * split, {"split one, ms": split, "searches, ms": word})
C.add("3 and both find them", {r[0] for r in order(A, "Parcel", None, False)} == set(long) == {r[0] for r in find(A, "Parcel", "w77", False)})
finish("waiting_words", C, "a find beside records that wait for their words is the same, and quick")

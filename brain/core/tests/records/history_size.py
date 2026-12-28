"""The change record at size: bytes per link change, per edit and per node made, in bulk statements, and the replay of the facts
still equal to the links after them (history.py holds who and when, forging and the random run)."""
import random, threading, time
import psycopg
from lib import *

w = World("core_record_size"); su = w.su; app = w.app; C = Checks()
run, one, rows, I = w.run, w.one, w.rows, fid
ref = lambda name, caller, sql, expect, params=None: C.refused(name, lambda: run(caller, sql, params), expect)
NODE = "INSERT INTO node (id, body) VALUES (%s, %s)"
w.mk(ALL, NODE, (ALL, "all")); P2, P3, P4 = w.person(2), w.person(3), w.person(4); PEOPLE = [P2, P3, P4]

# ---------- numbers: bytes per change, and the replay at size
def grow(fn, n):
    su.execute("VACUUM fact"); b = one("SELECT pg_total_relation_size('fact')"); fn(n)
    return round((one("SELECT pg_total_relation_size('fact')") - b) / n)
BODY = "lorem ipsum dolor sit amet " * 8      # 216 characters
# Fixture loads go in statements of at most 5,000 rows: one 20,000-row statement sat at 17-20 s of core_app's 30 s
# cap on a loaded host and failed the check by timing. This changes how the fixture is loaded, not what is checked: the same rows,
# the same counts, the same byte figures (growth divided by rows). The "bulk insert reaches the cap" limit stays in the register.
B = 5000
def chunks(xs): return [xs[i:i + B] for i in range(0, len(xs), B)]
big = [I(2000000 + g) for g in range(1, 5001)]   # 5,000 rows: the bytes are per row, so a fourth of the rows gives the same figures
for c in chunks(big): w.mk(P2, "INSERT INTO node (id, body) SELECT x, %s FROM unnest(%s::uuid[]) x", (BODY, c))
def many_links(n):
    for c in chunks(big[1:n + 1]): run(P2, "INSERT INTO link (src, dst, kind) SELECT x, %s, 100 FROM unnest(%s::uuid[]) x", (big[0], c))
def many_edits(n):
    for i in range(n // 1000): run(P2, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = ANY(%s)", (BODY + str(i), big[:1000]))
def many_nodes(n):
    for c in chunks([I(3000000 + g) for g in range(n)]): w.mk(P2, "INSERT INTO node (id, body) SELECT x, %s FROM unnest(%s::uuid[]) x", (BODY, c))
numbers = dict(bytes_per_link_change=grow(many_links, 4999), bytes_per_node_edit_216_char_body=grow(many_edits, 5000), bytes_per_node_create=grow(many_nodes, 5000),
               spike_numbers="an earlier measurement, bigint ids: 419 bytes per link change, 401 per edit of a 216-character body, 519 per node created")
t0 = time.time(); dbig = one("SELECT count(*) FROM link_replay_diff"); numbers["replay_seconds_big"] = round(time.time() - t0, 2)
numbers["links_at_big_replay"] = one("SELECT count(*) FROM link")
C.add("replay == link after the bulk writes too", dbig == 0, "%d links, %.2f s" % (numbers["links_at_big_replay"], numbers["replay_seconds_big"]))
C.add("end: no node without a lasting change link; closure has 0 differences", unruly(su) == 0 and one("SELECT core_closure_check()") == 0)
finish("history_size", C, "record: %s; %d bytes per link change, %d per edit of a 216-character body, %d per node created" %
       ("every change recorded in bulk too" if C.ok else "A CHECK FAILED", numbers["bytes_per_link_change"], numbers["bytes_per_node_edit_216_char_body"], numbers["bytes_per_node_create"]),
       numbers, "every tested write is plain SQL by role core_app with the caller in core.caller; comparisons by the stand's superuser; rules and walls on; "
       "bytes = growth of the fact table with its indexes over about 5,000 changes in bulk statements, after VACUUM; uuid ids; synchronous_commit off")

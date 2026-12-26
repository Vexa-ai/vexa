"""core_node_space_key (core/sql/records/ids.sql): a node at a key in a group's key space, made only by a member of
that group; the group holds change on it, so another member edits it and core_sum counts it as the group's. Anyone else is refused
the same way whether or not the node exists. The id matches seedkeys.space_key_id and never equals a caller's own core_key_id."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys
from lib import *

su, app = fresh_db("core_space_keys"); w = World("core_space_keys", su, app); C = Checks()
PART_OF = 109
B = w.person(9301, "group admin")
M1 = w.person(9302, "automation one")
M2 = w.person(9303, "automation two")
X = w.person(9304, "outsider")
Z = w.person(9305, "a stranger")
G = w.node(B, 9400, json.dumps({"kind": "Group", "name": "ledger"}))
w.join(B, M1, G); w.join(B, M2, G)
A = w.node(B, 9401, json.dumps({"kind": "Holder"}))
w.link(B, G, A, CHANGE); w.link(B, X, A, SEE)

def make(caller, key, body):
    return w.run(caller, "SELECT id::text, created FROM core_node_space_key(%s, %s, %s)", (G, key, json.dumps(body)))[0]

k1 = keys.space_key_id(G, "grant:g1")
r = make(M1, "grant:g1", {"kind": "Grant", "v": 10000000})
C.add("a member makes the node at the space key; the id is seedkeys.space_key_id", r == (k1, True), (r, k1))
C.add("the id is not the caller's own core_key_id of the same key", k1 != keys.key_id(M1, "grant:g1") and k1 != keys.key_id(G, "grant:g1"))
r2 = make(M2, "grant:g1", {"kind": "Grant", "v": 1})
C.add("another member asking the same key finds it again: nothing written (created false, body unchanged)",
      r2 == (k1, False) and json.loads(w.one("SELECT body FROM node WHERE id = %s", (k1,)))["v"] == 10000000, r2)
C.add("the maker is its creator", w.one("SELECT holder::text FROM core_creator WHERE node = %s", (k1,)) == M1)
C.add("the group holds change on it, written by the maker", w.rows("SELECT by::text FROM link WHERE src = %s AND dst = %s AND kind = 3", (G, k1)) == [(M1,)])
C.add("the maker keeps no change link of its own (it edits through the group only)",
      w.rows("SELECT src::text FROM link WHERE dst = %s AND kind = 3", (k1,)) == [(G,)], w.rows("SELECT src::text FROM link WHERE dst = %s AND kind = 3", (k1,)))
C.add("another member edits it (through the group's change)",
      w.act(M2, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Grant", "v": 10000000, "state": "available"}), k1)) == "done")
w.link(M1, k1, A, PART_OF); w.link(M1, X, k1, SEE)            # a grant on a node is its creator's to give
w.link(B, X, G, SEE)                                          # core_sum answers only to who may see the group
s = w.run(X, "SELECT total, counted FROM core_sum(%s, %s::smallint, false, 'v', %s, 'Grant')", (A, PART_OF, G))
C.add("core_sum counts it as the group's (made, linked and last written inside the group)", s and (int(s[0][0]), s[0][1]) == (10000000, 1), s)

k7 = make(M2, "entry:g7", {"kind": "Entry", "v": 5})[0]
w.unlink(M2, M2, G, MEMBER)                                    # M2 leaves the group
r = w.act(M2, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Entry", "v": 0}), k7))
C.add("REFUSED: a member who left the group no longer edits a record it made through the group", r != "done", r)
C.add("...and the record is unchanged", json.loads(w.one("SELECT body FROM node WHERE id = %s", (k7,)))["v"] == 5)
r = w.act(M1, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Entry", "v": 6}), k7))
C.add("a member still in the group edits it", r == "done", r)
r = w.act(Z, "SELECT * FROM core_node_space_key(%s, %s, %s)", (G, "grant:g2", "{}"))
C.add("REFUSED: a stranger may not make a node in the group's space", r.startswith("refused") and "member" in r, r)
r = w.act(Z, "SELECT * FROM core_node_space_key(%s, %s, %s)", (G, "grant:g1", "{}"))
C.add("REFUSED the same way for a key that exists (no oracle)", r.startswith("refused") and "member" in r, r)
r = w.act(X, "SELECT * FROM core_node_space_key(%s, %s, %s)", (G, "grant:g3", "{}"))
C.add("REFUSED: a outsider who only sees an Holder of the group is not in it", r.startswith("refused") and "member" in r, r)
C.add("nothing was made by the refusals", w.one("SELECT count(*) FROM node WHERE id = ANY(%s::uuid[])", ([keys.space_key_id(G, "grant:g2"), keys.space_key_id(G, "grant:g3")],)) == 0)
w.must(B, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 hour')", (Z, G))
r = w.act(Z, "SELECT * FROM core_node_space_key(%s, %s, %s)", (G, "grant:g4", json.dumps({"kind": "Grant"})))
C.add("a holder of a live change grant on the group may (as core_in_group says)", r == "seen", r)
w.unlink(B, Z, G, CHANGE)
r = w.act(Z, "SELECT * FROM core_node_space_key(%s, %s, %s)", (G, "grant:g5", "{}"))
C.add("REFUSED again once the grant is taken back", r.startswith("refused"), r)
r = w.act(M1, "SELECT * FROM core_node_space_key(%s, %s, %s)", (X, "grant:g6", "{}"))
C.add("REFUSED: a member of one group may not use another node as a space", r.startswith("refused"), r)
r = w.act(M1, "SELECT * FROM core_node_space_key(%s, %s, %s)", (G, "", "{}"))
C.add("REFUSED: an empty key", r.startswith("refused"), r)
C.add("core_space_key_id is the same function in SQL and in seedkeys", w.run(M1, "SELECT core_space_key_id(%s, %s)::text", (G, "x:1"))[0][0] == keys.space_key_id(G, "x:1"))
# core/sql/records/keys.sql: the create record keeps the key and its space; an alias in the space answers before the key's own id
C.add("the create record keeps the key and the space", w.one("SELECT body FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'node.create'",
      (k1,)) == {"op": "node.create", "rev": 1, "key": "grant:g1", "space": G})
w.run(M1, "SELECT core_key_alias(%s, %s, %s)", (G, "grant:g8", k7))     # M1 changes the entry through the group
r = make(M1, "grant:g8", {"kind": "Grant"})
C.add("a keyed create at an aliased space key answers the aliased node, existing", r == (k7, False), r)
C.add("...and nothing sits at the key's own id", w.one("SELECT count(*) FROM node WHERE id = %s", (keys.space_key_id(G, "grant:g8"),)) == 0)
su.close(); app.close()
finish("group_keys", C, "a node at a group's space key is made only by a member; the group holds change; others are refused the same way",
       {}, "core/sql; one group of two members, one admin, one outsider, one stranger; core_app through rules and walls")

"""F1 · erase can leave nodes that no one can change (/lifecycle-as-built § 3 F1; 13-erase.sql:32-36, :43-47).
Each path in its own small world. After the erase, I1 and I3 require: no node is left that no one can change, and what the
others still hold stays theirs. Expected to FAIL today: each failing check is a path reproduced.
  path 1  a node filed only in collections the erase removes (13:36 skips it, 13:47 ends its change and its `in` link)
  path 2  a group the person alone may change: 13:47 ends every member's membership and the group's change on what members made
          in its key space (37:42-43), 13:60 deletes the group
  path 3  the sweep without rule 3: 13:44 turns rule 3 off, then the sweep 13:47 starts ends a co-owner's grant the person wrote
  also    an expired grant counts as a co-owner (13:35), and no core_*check counts any of it (verify, 28:21-23)"""
import time
from lc import *

C = Checks(); numbers = {}

# ---------- path 1: filed nodes
w, op = world("core_lc_f1a")
P = person(w, 2, "P"); R = person(w, 3, "reader")
K = new(w, P, {"kind": "Collection", "name": "P's folder"})          # P's own collection, filed nowhere: in P's erase set
N = new(w, P, {"kind": "Note", "text": "filed note"})                 # filed in K: 13:36 keeps it out of the erase set
w.link(P, N, K, IN)
w.link(P, R, N, SEE)                                                   # a reader of the note
before = stranded(w)
st, rc = erase(w, P)
after = stranded(w)
C.add("setup: path 1 erase ran", st == "done", (st, rc))
C.add("F1 path 1: no node is left that no one can change (the note filed only in the person's own collection)",
      after == [], num("0 stranded", "%d stranded %s (before the erase: %d); the note survives: %s" % (len(after), after, len(before), w.one("SELECT count(*) FROM node WHERE id = %s", (N,)) == 1)))
C.add("F1 path 1: a node left behind is not still shown to a reader through a grant that survived (I1)",
      not (w.one("SELECT count(*) FROM node WHERE id = %s", (N,)) == 1 and w.run(R, "SELECT core_may_see(%s)", (N,))[0][0]),
      num("the note gone, or not readable", "the note is there and the reader still sees it"))
numbers["path1_stranded"] = len(after)

# ---------- path 2: a group the person alone may change
w, op = world("core_lc_f1b")
P = person(w, 2, "P (the team's only admin)"); B = person(w, 3, "B (a member)")
G = group(w, P, "team")
w.join(P, B, G)
X = w.run(B, "SELECT id::text FROM core_node_space_key(%s, 'work-1', %s)", (G, J({"kind": "Note", "text": "B's work in the team"})))[0][0]
ok_before = changes(w, B, X)
st, rc = erase(w, P)
after = stranded(w)
C.add("setup: path 2: before the erase, B changes the work B made in the team's key space", ok_before is True, ok_before)
C.add("setup: path 2 erase ran", st == "done", (st, rc))
C.add("F1 path 2: the work a member made in the team survives changeable by that member (I3)",
      changes(w, B, X) is True, num("B may change it", "B may change it: %s; node there: %s" % (changes(w, B, X), w.one("SELECT count(*) FROM node WHERE id = %s", (X,)) == 1)))
C.add("F1 path 2: no node is left that no one can change", after == [], num("0 stranded", "%d stranded %s" % (len(after), after)))
C.add("F1 path 2: erasing one member does not remove the team for the other members (I3)",
      w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (B, G)) == 1,
      num("B still a member of the team", "group node there: %s, B's memberships: %d" % (w.one("SELECT count(*) FROM node WHERE id = %s", (G,)) == 1,
                                                                                         w.one("SELECT count(*) FROM link WHERE src = %s AND kind = 1", (B,)))))
numbers["path2_stranded"] = len(after)

# ---------- path 3: the sweep without rule 3
w, op = world("core_lc_f1c")
P = person(w, 2, "P"); Z = person(w, 3, "Z"); Q = person(w, 4, "Q (maker)")
NN = new(w, Q, {"kind": "Note", "text": "Q's note, shared"})          # P did not make it
w.link(Q, P, NN, CHANGE)                                               # Q grants P
w.link(P, Z, NN, CHANGE)                                               # P grants Z: Z's grant is written by P
w.unlink(Q, Q, NN, CHANGE)                                             # Q steps back: change from P and Z only
ok_before = changes(w, Z, NN)
st, rc = erase(w, P)
after = stranded(w)
C.add("setup: path 3: before the erase, Z changes the note", ok_before is True, ok_before)
C.add("setup: path 3 erase ran", st == "done", (st, rc))
C.add("F1 path 3: a co-owner's grant the erased person wrote survives the erase (Z still changes the note, I3)",
      changes(w, Z, NN) is True, num("Z may change it", "Z may change it: %s; Z's change links on it: %d" % (changes(w, Z, NN),
                                     w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (Z, NN)))))
C.add("F1 path 3: no node is left that no one can change", after == [], num("0 stranded", "%d stranded %s" % (len(after), after)))
numbers["path3_stranded"] = len(after)

# ---------- all paths: an expired grant counts as a co-owner; verify counts none of it
w, op = world("core_lc_f1d")
P = person(w, 2, "P"); Q = person(w, 3, "Q")
E = new(w, P, {"kind": "Note", "text": "P's note, once shared for a second"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 second')", (Q, E))   # Q's grant, ended by the clock
time.sleep(1.5)
v0 = verify_faults(w)
st, rc = erase(w, P)
after = stranded(w); v1 = verify_faults(w)
C.add("setup: expired-grant erase ran", st == "done", (st, rc))
C.add("F1 (all paths): an expired grant does not keep the person's own note out of the erase (no stranded node)",
      after == [], num("0 stranded (the note erased)", "%d stranded %s" % (len(after), after)))
C.add("F1 (all paths): verify counts the nodes no one can change (28:21-23)",
      v1 - v0 >= len(after) and (len(after) == 0 or v1 > v0), num(">= %d more faults" % len(after), "%d faults before, %d after" % (v0, v1)))
numbers["expired_stranded"] = len(after); numbers["verify_faults_before_after"] = [v0, v1]

finish("40_lc_f1_stranded", C, "F1: erase leaves nodes no one can change (paths 1-3, expired co-owner, verify blind)", numbers,
       "four fresh databases on the stand; every act under test is core_app with core.caller set; setup as in core/tests/lib.py")

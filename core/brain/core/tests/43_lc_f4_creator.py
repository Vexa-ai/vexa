"""F4 · creator rights outlive the creator (lifecycle-as-built § 3 F4).
A creator row goes only with its node (25:20), so a surviving node keeps the tombstone as its creator.
  (a) a grant the creator wrote is ended only by the creator or its holder (33:90-95), and the sweep skips the person's own
      creations (27:31): after the erase, the co-owner can never end it (I1);
  (b) landing needs the scope's creator (33:117-120): a surviving group the erased person made can never land a newer version (I3).
Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f4")
P = person(w, 2, "P (creator)"); Q = person(w, 3, "Q (co-owner)"); R = person(w, 4, "R (reader P let in)")

# (a) a node P made and shares: Q co-owns it, P let R read it
N = new(w, P, {"kind": "Note", "text": "P's shared note"})
w.link(P, Q, N, CHANGE); w.link(P, R, N, SEE)
# (b) a group P made and shares the admin role of; a setup already landed on it
G = group(w, P, "P's team"); w.link(P, Q, G, CHANGE)
S1 = new(w, P, {"kind": "Setup", "name": "team-tools", "version": 1}); w.link(P, Q, S1, CHANGE); w.link(P, G, S1, 110)
S2 = new(w, Q, {"kind": "Setup", "name": "team-tools", "version": 2})

st, rc = erase(w, P)
C.add("setup: the erase ran", st == "done", (st, rc))
C.add("setup: the note and the team survive (Q co-owns both)", w.one("SELECT count(*) FROM node WHERE id IN (%s, %s)", (N, G)) == 2)
creators = w.one("SELECT count(*) FROM core_creator WHERE holder = %s", (P,))
r_end = w.act(Q, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (R, N))
C.add("F4 (a): the surviving co-owner can end a grant the erased creator wrote (I1)", r_end == "done",
      num("done", "%s; nodes still naming the tombstone as creator: %d" % (r_end, creators)))
r_land = w.act(Q, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (G, S2))
C.add("F4 (b): the surviving admin can land a newer version on the team the erased person made (I3)", r_land == "done", num("done", r_land))
numbers.update(end_grant=r_end, land_newer=r_land, creator_rows_naming_tombstone=creators)

finish("43_lc_f4_creator", C, "F4: creator rights outlive the creator", numbers, "one fresh database on the stand; acts as core_app")

"""F14 · a tombstone still counts as someone who can act (lifecycle-as-built § 3 F14).
Erase keeps the person's own change link (13:47), so the tombstone stays in core_identity (25:18), and rule 3 counts any identity
as a holder someone can act as (25:47-50). Here Y holds change on N, grants change on N to T's tombstone, and ends its own change.
I3 requires the last step to be refused: N would be left with no one who can change it. Expected today: allowed, N stranded.
Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f14")
Y = person(w, 2, "Y (holder)"); T = person(w, 3, "T (erased)")
st, rc = erase(w, T)
C.add("setup: T erased; its tombstone still holds change on itself, so it is in core_identity",
      st == "done" and w.one("SELECT count(*) FROM core_identity WHERE id = %s", (T,)) == 1, (st, rc))
N = new(w, Y, {"kind": "Note", "text": "Y's note"})
r_grant = w.act(Y, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (T, N))
r_end = w.act(Y, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (Y, N))
holders = [r[0] for r in w.rows("SELECT src::text FROM link WHERE dst = %s AND kind = 3 AND until IS NULL", (N,))]
C.add("F14: ending the last live holder's change is refused while only a tombstone would hold change (I3)", r_end != "done",
      num("refused", "grant to the tombstone %s; end own change %s; change now held by %s (the tombstone only: %s); N stranded: %s"
          % (r_grant, r_end, holders, holders == [T], N in stranded(w))))
numbers.update(grant_to_tombstone=r_grant, end_own_change=r_end, holders_after=len(holders), tombstone_only=holders == [T], stranded=N in stranded(w))

finish("50_lc_f14_tombstone", C, "F14: a tombstone still counts as someone who can act", numbers, "one fresh database on the stand; acts as core_app")

"""F12 (b) · erase counts an expired grant as a co-owner (lifecycle-as-built § 3 F12); F12 (a) is 48_lc_f12a_expired.py.
A see or change link may carry an end time (03:23, 03:27). Erase still counts an expired change grant as a co-owner (13:35 has no
`until` filter).
  (b) P grants Z change on N and see on M, each ending in one second; then P erases themselves: Z's grant has ended, so P alone
      could change N, and I1 requires N to go with P (in the erase set).
Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f12b")
P = person(w, 2, "P (maker)"); Z = person(w, 3, "Z (grants ended by the clock)")
N = new(w, P, {"kind": "Note", "text": "P's note; Z's change on it has ended"})
M = new(w, P, {"kind": "Note", "text": "P's note; Z's see on it has ended"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 second')", (Z, N))
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (Z, M))
time.sleep(1.5)
C.add("setup: both end times have passed, and Z may no longer change N", w.one("SELECT count(*) FROM link WHERE src = %s AND until <= now()", (Z,)) == 2
      and not changes(w, Z, N))

# (b) erase counts the ended grant as a co-owner
st, rc = erase(w, P)
C.add("setup: the erase ran", st == "done", (st, rc))
n_left = w.one("SELECT count(*) FROM node WHERE id = %s", (N,))
m_left = w.one("SELECT count(*) FROM node WHERE id = %s", (M,))
C.add("setup: M (only a see grant ended on it) is erased with P", m_left == 0, m_left)
C.add("F12 (b): N, which only P could still change, is erased with P (I1)", n_left == 0,
      num("N erased; erase set 2 nodes", "N kept (erase set %s node(s)), stranded: %s, Z's ended change row still there: %d"
          % (rc.get("nodes") if isinstance(rc, dict) else rc, N in stranded(w),
             w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (Z, N)))))
numbers.update(erase_set_nodes=rc.get("nodes") if isinstance(rc, dict) else None, n_kept=n_left, n_stranded=N in stranded(w))

finish("48_lc_f12b_expired", C, "F12 (b): erase counts an expired grant as a co-owner", numbers,
       "one fresh database on the stand; end times one second ahead, then 1.5 s of wall clock; acts as core_app")

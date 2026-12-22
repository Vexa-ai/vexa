"""F12 (a) · expired grants are never removed (lifecycle-as-built § 3 F12); F12 (b) is 48_lc_f12b_expired.py.
A see or change link may carry an end time (03:23, 03:27). Nothing deletes a link once that time has passed: the only link deletes
are 13:47, 14:37, 25:156, 25:231, 27:34, 27:103, 37:43 and server.py:350, and 27:6-7 calls clock expiry "not decided at the time".
  (a) P grants Z change on N and see on M, each ending in one second; after that second I1 requires both rows gone.
Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f12a")
P = person(w, 2, "P (maker)"); Z = person(w, 3, "Z (grants ended by the clock)")
N = new(w, P, {"kind": "Note", "text": "P's note; Z's change on it has ended"})
M = new(w, P, {"kind": "Note", "text": "P's note; Z's see on it has ended"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 second')", (Z, N))
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (Z, M))
time.sleep(1.5)
C.add("setup: both end times have passed, and Z may no longer change N", w.one("SELECT count(*) FROM link WHERE src = %s AND until <= now()", (Z,)) == 2
      and not changes(w, Z, N))

# (a) the rows outlive their end time
left = w.one("SELECT count(*) FROM link WHERE src = %s AND until IS NOT NULL AND until <= now()", (Z,))
C.add("F12 (a): a grant whose end time has passed is removed (I1)", left == 0,
      num("0 rows", "%d rows (Z change on N, Z see on M), ended %s ago" % (left, w.one("SELECT (now() - max(until))::text FROM link WHERE src = %s", (Z,)))))
numbers.update(ended_rows_left=left)

finish("48_lc_f12a_expired", C, "F12 (a): expired grants are never removed", numbers,
       "one fresh database on the stand; end times one second ahead, then 1.5 s of wall clock; acts as core_app")

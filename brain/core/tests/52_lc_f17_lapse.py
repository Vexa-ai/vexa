"""F17 · a grant that lapses by the clock writes no fact (lifecycle-as-built § 3 F17).
The change record of a link is written by a trigger on insert, update and delete (07:31-46): link.add, link.until, link.remove.
A grant that reaches its end time changes no row, so nothing is written; 41:11-12 names it among the "clocks that write no fact".
Here P grants Z see and change on N, each ending in one second. I3 requires the lapse of each to be on N's record (a link.remove or
link.until fact at or after its end time). Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f17")
P = person(w, 2, "P (maker)"); Z = person(w, 3, "Z (grants ended by the clock)")
N = new(w, P, {"kind": "Note", "text": "P's note"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (Z, N))
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 second')", (Z, N))
ends = w.one("SELECT max(until) FROM link WHERE src = %s AND dst = %s", (Z, N))
added = w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'link.add' AND body ? 'until'", (N,))
C.add("setup: both grants are on N's record as link.add with their end time", added == 2, added)
time.sleep(1.5)
C.add("setup: both end times have passed", w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND until <= now()", (Z, N)) == 2)
lapse = w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' IN ('link.remove', 'link.until') AND at >= %s - interval '1 second'", (N, ends))
seen_by_z = w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' IN ('link.remove', 'link.until')", (Z,))
C.add("F17: each grant that lapsed by the clock is on N's record (I3)", lapse >= 2,
      num(">= 2 facts (one per lapse)", "%d on N, %d on Z's side; N's record still says both grants were added and never ended" % (lapse, seen_by_z)))
numbers.update(lapsed=2, lapse_facts_on_node=lapse, lapse_facts_on_holder=seen_by_z, add_facts=added)

finish("52_lc_f17_lapse", C, "F17: a grant that lapses by the clock writes no fact", numbers,
       "one fresh database on the stand; end times one second ahead, then 1.5 s of wall clock; acts as core_app")

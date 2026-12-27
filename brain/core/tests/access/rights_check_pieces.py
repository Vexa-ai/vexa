"""rights_check_pieces.py · the compare of rights in force in pieces visits every record once a pass: a record with thousands of former
holders among ordinary ones does not make it pass over the records after it, and a hole made after that record is found and mended."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_check_pieces")
P, Z = person(w, 2, "P"), person(w, 3, "Z")
ended = lambda holders, n: [w.must(P, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 2 FROM unnest(%s::text[]) x", (n, holders)),
                            w.must(P, "DELETE FROM link WHERE dst = %s AND kind = 2 AND src = ANY (%s::uuid[])", (n, holders))]
holders = [person(w, 1000 + k, "h%d" % k) for k in range(3000)]       # made first: their records sort before the notes
notes = [new(w, P, {"kind": "Note", "text": "n%d" % i}) for i in range(51)]
for i, n in enumerate(notes): ended(holders if i == 10 else [Z], n)
w.su.execute("DELETE FROM right_end WHERE node = %s", (notes[-1],))      # a hole, in a record after the long one
C.add("the hole is there", w.one("SELECT core_rights_now_check()") >= 1)
new_way = w.one("SELECT count(*) FROM pg_proc WHERE proname = 'core_rights_check_more' AND pronargs = 2") > 0
calls = 0
while calls < 400:
    calls += 1
    w.su.execute("SELECT core_rights_check_more(1000, 0)" if new_way else "SELECT core_rights_check_more(10)")
    if w.one("SELECT passed_at IS NOT NULL FROM rights_check WHERE name = 'rights'"): break
numbers.update(calls=calls, check=w.rows("SELECT node::text, found, last FROM rights_check"))
C.add("a whole pass finds the hole after the long record, and mends it", w.one("SELECT last FROM rights_check") >= 1
      and w.one("SELECT core_rights_now_check()") == 0, numbers)
finish("rights_check_pieces", C, "the compare in pieces visits every record once a pass", numbers)

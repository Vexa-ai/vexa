"""A record whose maker was erased, and whose maker's place still stands with them, is counted while a living person could take the place, and the
repair gives it to the person who has had a lasting right of their own to change the record the longest. Where nobody has one the place stays,
and a living maker keeps theirs. The repair gives and takes no right."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_creator_repair")
P = person(w, 2, "P"); Q = person(w, 3, "Q"); R = person(w, 4, "R")
team = group(w, R, "R's team")
note = lambda who, t: new(w, who, {"kind": "Note", "text": t})
two, by_group, timed, living = note(P, "two hold it"), note(P, "a group holds it"), note(P, "until a time"), note(Q, "its maker lives")
w.link(P, R, timed, CHANGE, "2099-01-01"); w.link(P, team, timed, CHANGE)
w.link(P, Q, two, CHANGE); w.link(P, R, two, CHANGE); w.link(P, team, by_group, CHANGE); w.link(Q, R, living, CHANGE)
maker = lambda n: w.one("SELECT holder::text FROM core_creator WHERE node = %s", (n,))
count = lambda: w.one("SELECT core_creator_count()")
links = lambda: w.rows("SELECT src, dst, kind, until, by FROM link ORDER BY 1, 2, 3")
C.add("before: nothing to count, and P is the maker", count() == 0 and [maker(n) for n in (two, by_group, timed)] == [P] * 3, count())

st, rc = erase(w, P); C.add("P is deleted", st == "done", (st, rc))
C.add("the erase gives the place on, and leaves it where only a group or a right with an end is", maker(two) == Q and maker(by_group) == P == maker(timed)
      and count() == 0, (maker(two), maker(by_group), maker(timed), count()))
w.su.execute("UPDATE core_creator SET holder = %s WHERE node = %s", (P, two))      # as an erase that did not give the place on left it
before = links()
C.add("a place somebody could take is counted, and only that one", count() == 1, count())
r = w.run_owner(op, "SELECT core_creator_repair()")[0][0]
C.add("the repair moves one place, to the person who had the right first", r == 1 and maker(two) == Q, (r, maker(two)))
C.add("nobody could take the others: they stay", maker(by_group) == P == maker(timed))
C.add("a living maker keeps the place", maker(living) == Q)
C.add("no right was given or taken", links() == before)
C.add("nothing is left, and a second run moves nothing", count() == 0 and w.run_owner(op, "SELECT core_creator_repair()")[0][0] == 0, count())
for f in ("core_creator_count", "core_creator_repair"):
    r = w.act(Q, "SELECT %s()" % f); C.add("the application does not call %s" % f, "permission denied" in r, r)

finish("creator_repair", C, "an erased maker's place goes to who has had the right to change the record longest", numbers, "one fresh database; acts as core_app, the repair as the owner")

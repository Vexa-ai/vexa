"""A right whose time is up gives nothing from that moment. Its row stays, with its end time: the row says when it ended, and the same right can
be given again."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_expired_grants")
P = person(w, 2, "P"); Z = person(w, 3, "Z"); M = person(w, 4, "a member"); G = group(w, P, "a group"); w.join(P, M, G)
note, seen, team = (new(w, P, {"kind": "Note", "text": t}) for t in ("change", "see", "for the group"))
until = lambda who, n, kind: w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, now() + interval '1 second')", (who, n, kind))
until(Z, note, CHANGE); until(Z, seen, SEE); until(G, team, CHANGE)
reads = lambda who, n: len(w.run(who, "SELECT 1 FROM node WHERE id = %s", (n,)))
C.add("while they run, they hold", w.may(Z, note, CHANGE) and reads(Z, seen) == 1 and w.may(M, team, CHANGE))
time.sleep(1.5)
C.add("then the holder neither changes nor sees", not w.may(Z, note, CHANGE) and not w.may(Z, note) and not w.may(Z, seen))
C.add("nor does a member of a group that held one", not w.may(M, team, CHANGE) and not w.may(M, team))
C.add("the walls say the same", (reads(Z, note), reads(Z, seen), reads(M, team)) == (0, 0, 0))
r = w.act(Z, "UPDATE node SET body = 'x', rev = 2 WHERE id = %s", (note,))
C.add("an edit changes nothing", w.one("SELECT rev FROM node WHERE id = %s", (note,)) == 1, r)
r = w.act(Z, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (M, note)); C.add("and the holder gives nobody a right", r != "done", r)
C.add("the rows stay, with their end", w.one("SELECT count(*) FROM link WHERE until <= now()") == 3)
r = w.act(P, "UPDATE link SET until = now() + interval '1 hour' WHERE src = %s AND dst = %s", (Z, note))
C.add("the owner gives the same right again", r == "done" and w.may(Z, note, CHANGE), r)

finish("expired_grants", C, "a right whose time is up gives nothing, though its row stays", numbers, "one fresh database; end times one second ahead; acts as core_app")

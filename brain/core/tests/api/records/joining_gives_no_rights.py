"""Joining a group gives the group's members and its owner no right over the person who joined. As core_app, a person as the caller."""
import _here
from lib import *

w = World("doors_joining"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
owner, ann, ben = w.person(2, "Olga"), w.person(3, "Ann"), w.person(4, "Ben")
team = w.node(owner, 100, "team")
w.join(owner, ann, team); w.join(owner, ben, team)
note = w.node(ann, 101, "Ann's own note")

C.add("Ann is a member of the team", w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (ann, team)) == 1)
C.add("the team's owner may not change Ann", w.may(owner, ann, CHANGE) is False)
C.add("another member may not change Ann", w.may(ben, ann, CHANGE) is False)
C.add("nor see what Ann made for herself", w.may(ben, note) is False and w.may(owner, note) is False)
C.add("nor end Ann", w.act(owner, "SELECT core_end(%s, 'gone')", (ann,)).startswith("refused"))
C.add("nor take Ann out by her own link", w.act(ben, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (ann, team)) != "done")

finish("doors_joining_gives_no_rights", C, "joining gives no rights over the person")

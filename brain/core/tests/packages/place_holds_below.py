"""What is put in force at a place holds there and in every place inside it, however deep, and nowhere else (sql/packages/places.sql).
  a group three levels down under a team: the team's kind shapes writes there; a neighbour group is untouched;
  only the maker of a place puts anything in force there; what a member writes there is not read by the neighbour."""
from lib import *

C = Checks(); B = Brain("core_pkg_place_holds_below"); w = B.w
make = lambda me, body: w.act(me, "SELECT core_node_new(%s)", (J(body),))

team = B.new(B.ann, {"kind": "Group", "name": "team"}); w.link(B.ann, B.ann, team, MEMBER)
inner = team
for depth in range(3):
    g = B.new(B.ann, {"kind": "Group", "name": "level %d" % depth}); w.link(B.ann, g, inner, MEMBER); inner = g
w.join(B.ann, B.cat, inner)
side = B.new(B.bob, {"kind": "Group", "name": "neighbour"}); w.link(B.bob, B.bob, side, MEMBER)

C.add("somebody who did not make the place may not put a package in force there", refused(B.apply([release("Desk")], me=B.bob, at=team)))
a = B.look_then_apply([release("Desk", kind="Ticket", field="t", seen_by=team)], me=B.ann, at=team); C.add("its maker may", went(a), (a, "team", team))
C.add("three places down its kind holds: a Ticket without t is refused", make(B.cat, {"kind": "Ticket"}).startswith("refused"))
C.add("and its tool is offered there", "desk_note" in B.tools(B.cat), B.tools(B.cat))
C.add("the neighbour writes a Ticket freely", make(B.bob, {"kind": "Ticket"}) == "seen")
C.add("and is offered no tool of it", "desk_note" not in B.tools(B.bob), B.tools(B.bob))

note = B.new(B.cat, {"kind": "Ticket", "t": "1"}); B.put_in(B.cat, note, inner)
C.add("what is written inside is not read by the neighbour", not B.sees(B.bob, note))

finish("place_holds_below", C, "what is in force at a place holds below it at any depth, and nowhere else")

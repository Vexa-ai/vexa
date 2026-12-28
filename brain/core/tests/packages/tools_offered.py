"""The tools a person is offered are those of the packages in force where the person is (sql/packages/tools.sql core_tools_offered).
  a package in force at «all» offers its tool to everyone; one in force in a group, to its members only;
  a version that replaces the tool offers the new one alone; a version without it offers it no more."""
from lib import *

C = Checks(); B = Brain("core_pkg_tools_offered"); w = B.w

C.add("an empty brain offers no tool", B.tools(B.ann) == [], B.tools(B.ann))
B.look_then_apply([release("Loop")])
C.add("in force at «all»: everyone is offered its tool", all("loop_note" in B.tools(p) for p in (B.ann, B.bob, B.op)))

team = B.new(B.ann, {"kind": "Group", "name": "team"}); w.link(B.ann, B.ann, team, MEMBER)
a = B.look_then_apply([release("Desk", kind="Ticket", field="t", seen_by=team)], me=B.ann, at=team)
C.add("the maker of a group puts a package in force there", went(a), (a, "team", team, "ann", B.ann))
C.add("its tool is offered to the group's member", "desk_note" in B.tools(B.ann), B.tools(B.ann))
C.add("and to nobody outside it", "desk_note" not in B.tools(B.bob), B.tools(B.bob))

renamed = release("Loop", "1.1.0"); renamed["records"][2]["body"]["name"] = "loop_write"
B.look_then_apply([renamed])
C.add("a replaced tool leaves the list and the new one is offered", "loop_note" not in B.tools(B.bob) and "loop_write" in B.tools(B.bob), B.tools(B.bob))

B.look_then_apply([release("Desk", "2.0.0", kind=None, tool=False, seen_by=team)], me=B.ann, at=team)
C.add("a version without the tool offers it no more", "desk_note" not in B.tools(B.ann), B.tools(B.ann))

finish("tools_offered", C, "a person is offered the tools of what is in force where they are")

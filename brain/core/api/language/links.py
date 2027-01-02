"""The kinds of link that the Brain itself knows, each with its number in the database. Those that Packages declare have numbers from 100 up, and no name here.

The one list of them outside the database: whoever needs to know whether a link is a Right asks this file. What a Right lets somebody do is said in core/sql/access/rules.sql alone."""

# What says who may do what. Written from the head of core/sql/access/rules.sql by `shared/checks/made rights write`, and never by hand
OF_THE_RULES = {
    "see": (2, "right"),
    "change": (3, "right"),
    "keep": (4, "right"),
    "lies_in": (7, "lies_in"),
    "at_most_nothing": (11, "limit"),
    "at_most_see": (12, "limit"),
    "at_most_change": (13, "limit"),
    "installed": (110, "package"),
}
OTHERS = {"in": 5, "owned_by": 6, "shown_in": 10}       # lies in a Collection; ends with; goes out by a Site. None of them gives a Right. The numbers are told beside link.kind in core/sql/tables/tables.sql

NUMBERS = {**{name: number for name, (number, _) in OF_THE_RULES.items()}, **OTHERS}
RIGHTS = tuple(name for name, (_, means) in OF_THE_RULES.items() if means == "right")
OF_THE_BRAIN = tuple(NUMBERS)
TIES = ("in", "owned_by")                                # what files a Node, and what it ends with
SAY_WHO_MAY = tuple(OF_THE_RULES)                         # a Right, a limit, a lying in a Group, a Package put on

"""Which made-up Packages do the stories of packages and of install put in? Each version is whole, as the installer would send it. Nobody real is in them."""

ALL = "00000000-0000-0000-0000-000000000001"
SETUP = {"kind": "in", "to": "@setup"}


def node(name, body, links=(SETUP,), **more):
    return {"name": name, "body": body, "links": list(links), **more}


def kind(name, fields, **more):
    return node("kind:" + name, {"kind": "Kind", "name": name, "shape": "Kind/2", "mode": "refuse", "fields": fields, **more})


def tool(name, *steps, **more):
    return node("tool:notes/" + name, {"kind": "Tool", "name": name, "description": "made up", "input_schema": {"type": "object", "properties": {}}, "steps": list(steps), **more})


PART_OF = 451
LINE, WORDS = {"line": {"type": "string", "max": 80}}, {"words": {"type": "string", "max": 80}}
MEMOS = node("collection:notes/memos", {"kind": "Collection", "name": "Memos", "each": True})
ADD, SEAL = tool("add_memo", {"op": "make", "body": {"kind": "Memo"}}), tool("add_seal", {"op": "make", "body": {"kind": "Seal"}})
SEALED = kind("Seal", LINE, written_by=["add_seal"])
SAYING = node("node-fact:notes/stamp", {"kind": "NodeFact", "name": "stamp", "package": "Notes", "fields": {}})
TURNED = kind("Memo", WORDS, turn={"rename": {"line": "words"}})
MADE_UP = node("connection:made-up", {"kind": "Connection", "name": "made-up"})


def asks_a_service(short):
    """an Automation that asks one for nobody, and the Account it acts by. In a Package of one Group it does not run"""
    return [node("automation-identity:@seed:automations:" + short, {"kind": "Identity", "name": short}),
            node("automation:%s/ask" % short, {"kind": "Automation", "name": "Ask", "run_as": "@identity:automations:" + short, "trigger": {"every": 3600},
                                               "steps": [{"op": "ask_service", "connection": "made-up", "call": "list"}]})]


def helpers(short):
    """a Group where what the Package does by itself has a Right"""
    return [node("automation-identity:@seed:automations:" + short, {"kind": "Identity", "name": short}),
            node("group:%s/helpers" % short, {"kind": "Group", "name": "Helpers"}, links=(), rights=[{"right": "change", "who": "@identity:automations:" + short}])]


def hound(*groups):
    """an Automation that lies in these Groups, each of them closed and brought by its Package"""
    ours = [node("group:hounds/" + name, {"kind": "Group", "name": name}, links=(), rights=[{"right": "change", "who": "@identity:automations:hounds"}]) for name in ("yard", "barn")]
    return [node("automation-identity:@seed:automations:hounds", {"kind": "Identity", "name": "hounds"}), *ours,
            node("automation:hounds/bark", {"kind": "Automation", "name": "Bark", "run_as": "@identity:automations:hounds", "trigger": {"every": 3600}, "steps": [{"op": "require"}]},
                 links=(SETUP, *({"kind": "lies_in", "to": "@seed:group:hounds/" + name} for name in groups)))]


def post(host, script):
    """a Connection that sends to this host, and a script"""
    return [node("connection:post", {"kind": "Connection", "name": "post", "host": host, "auth": "none"}),
            node("file:post/a.js", {"kind": "File", "content": script, "content_type": "text/javascript; charset=utf-8"})]


def work(name, value="waits", **more):
    """what is said of the jobs of the Kind Chore"""
    return node("declaration:made-up/work:" + name, {"kind": "GlobalDeclaration", "key": "work:" + name, "value": {
        "kind": "Chore", "waits": {"field": "stage", "value": value, "ends": ["done"]}, "asked": {"field": "asked", "kind": "ChoreAsked"}, "title": "title", "how": "how", "about": "about",
        "tools": {word: "end_chore" for word in ("reached", "done", "failed", "put_down")}, **more}})


CHORE = kind("Chore", {"stage": {"type": "string", "values": ["waits", "later", "done"]}, "asked": {}})
CHORE_ASKED = kind("ChoreAsked", {"title": {}, "how": {}, "cost": {}}, stays=True)

FINLAND = node("outline:lands/land/fi", {"kind": "Land", "line": "Finland"}, links=(SETUP, {"kind": "part_of", "to": "@seed:outline:lands/land/north"}))


def lands(north, *more):
    """what everybody ties their own to: a region, and what lies in it"""
    return [kind("Land", LINE), node("link:lands/part_of", {"kind": "LinkKind", "code": PART_OF, "name": "part_of"}), node("outline:lands/land/north", {"kind": "Land", "line": north}), *more]


ALONG = 453


def roads(many):
    """so many, each tied to the one before, that the write of them is long"""
    return [kind("Road", LINE), node("link:atlas/along", {"kind": "LinkKind", "code": ALONG, "name": "along"}),
            *(node("outline:atlas/road/%d" % nth, {"kind": "Road", "line": "Road %d" % nth},
                   links=(SETUP, *([{"kind": "along", "to": "@seed:outline:atlas/road/%d" % (nth - 1)}] if nth else []))) for nth in range(many))]


def album(field):
    """pictures that end a day after nobody names them, and go a day later"""
    return [kind("Sitter", {"picture": {"type": "string", "max": 36}}), kind("Portrait", LINE, keep={"ended_days": 1, "unnamed": {"days": 1, "in": {"Sitter": field}}})]


def leaves(**more):
    """what goes some days after it ended; how many, a Setting says"""
    return [kind("Leaf", LINE, keep={"ended_days": {"setting": "shelf.kept"}}),
            node("setting:shelf/kept", {"kind": "Setting", "key": "kept", "type": "number", "usual": 4, "least": 1, "risks": "deletes", "says": "so many days an ended leaf stays", **more})]


CAME = 452


def talks(**more):
    """a talk, and who came to it"""
    return [kind("Visitor", LINE), kind("Talk", LINE, **more), node("link:talks/came", {"kind": "LinkKind", "code": CAME, "name": "came"})]


WALL = node("collection:boards/wall", {"kind": "Collection", "name": "Wall"})


def filed(name, collection):
    """one that goes into a Collection besides"""
    return node("outline:made-up/" + name, {"kind": name.capitalize(), "line": "made up"}, links=(SETUP, {"kind": "in", "to": "@seed:" + collection["name"]}))


VERSIONS = {
    ("Notes", "1"): [kind("Memo", LINE), SEALED, SAYING, ADD, SEAL, MEMOS],
    ("Notes", "2"): [TURNED, SEALED, SAYING, SEAL, MEMOS],                        # the field has another name, and one Tool goes
    ("Notes", "3"): [TURNED, SEALED, SAYING, ADD, SEAL, MEMOS],                   # that Tool is there again
    ("Caller", "1"): [MADE_UP, kind("Call", LINE), *asks_a_service("caller")],
    ("Caller", "2"): [MADE_UP, kind("Call", LINE)],                               # nobody asks any more
    ("Asker", "1"): asks_a_service("asker"),
    ("Crew", "1"): helpers("crew"),
    ("Staff", "1"): helpers("staff"),
    ("Hounds", "1"): hound("yard"),
    ("Hounds", "2"): hound("barn"),                                              # it lies elsewhere now
    ("Hounds", "3"): hound("barn", "yard"),
    ("Core", "1"): [kind("Program", LINE)],                                       # what the core itself goes by
    ("Asks", "1"): [kind("Vow", LINE), tool("add_vow", {"op": "make", "body": {"kind": "Vow"}}, confirm=True)],
    ("Hosts", "1"): [node("declaration:hosts/meeting.hosts", {"kind": "GlobalDeclaration", "key": "meeting.hosts", "value": ["meet.example"]})],
    ("Hosts", "2"): [node("declaration:hosts/meeting.hosts", {"kind": "GlobalDeclaration", "key": "meeting.hosts", "value": ["https://meet.example/a"]})],
    ("Chores", "1"): [CHORE, CHORE_ASKED, tool("end_chore", {"op": "edit", "body": {"stage": "done"}}), work("chores", most_cents="cost")],
    ("Errands", "1"): [work("errands", value="later")],                           # it waits at another stage than Chores says
    ("Errands", "2"): [work("errands", asked={"field": "asked", "kind": "Chore"})],  # and here what was asked for stands elsewhere, and could be changed
    ("Errands", "3"): [work("errands", most_cents="cost")],
    ("Post", "1"): post("post.example", "one\ntwo"),
    ("Post", "2"): post("away.example", "one\nthree\nfour"),                      # it sends elsewhere, and its script is another
    ("Mottos", "1"): [kind("Motto", LINE)],
    ("Mottos", "2"): [kind("Motto", LINE), kind("Proverb", LINE)],                # one Kind more
    ("Pads", "1"): [kind("Pad", {**LINE, **WORDS})],
    ("Pads", "2"): [kind("Pad", {**LINE, "words": {"type": "string", "max": 3}})],  # longer words do not fit any more
    ("Lands", "1"): lands("North", FINLAND),
    ("Lands", "2"): lands("The North"),                                          # one has another name, and one goes
    ("Atlas", "1"): roads(1000),
    ("Album", "1"): album("picture"),
    ("Album", "2"): album("pictur"),                                             # looked for in a field that nobody has
    ("Shelf", "1"): leaves(),
    ("Shelf", "2"): leaves(risks="none"),                                        # nobody would be told what a change of it does
    ("Shelf", "3"): leaves(least=0),
    ("Talks", "1"): talks(),
    ("Talks", "2"): talks(turn={"links": {"came": {"to": ["Visitor"]}}}),
    ("Talks", "3"): talks(turn={"links": {"came": {"from": ["Visitor"]}}}),
    ("Bells", "1"): [tool("ring", {"op": "make", "body": {"kind": "Peal"}})],
    ("Boards", "1"): [WALL],
    ("Posters", "1"): [kind("Poster", LINE), filed("poster", WALL)],             # on a board that another Package brought
    ("Slips", "1"): [kind("Slip", LINE), filed("slip", MEMOS)],                  # where each Group has its own
    ("Window", "1"): [node("site:window/all", {"kind": "Site", "name": "Window"})],
    ("Odd", "1"): [node("global-declaration:odd", {"kind": "GlobalDeclaration", "key": "web.shelf", "value": True})],
}


def package(name, version, changed=False):
    """as it is sent. changed: the same number with other contents. With no version it is taken out"""
    if version is None: return {"name": name}
    return {"name": name, "version": version, "uses": {}, "rules": ["other words"] if changed else [], "source": {}, "files": {}, "nodes": VERSIONS[name, version]}

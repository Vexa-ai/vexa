from pkg import Field, Node, Ref, Tool, arg, do, it


# Automations (pkg/automations.py) are run by the core's worker as the package's own identity, made at install. Each declares
# its expected interval, kept on the package's Installed record. Each step commits alone, so pkg keeps a run
# whole by pattern: one write between outside calls (the next write is another automation, set off by this one's); a record
# is made by a keyed create, never a bare fact; a schedule reads what is there now (for_each), or only requests and lets the
# mapping write. An install is refused when an automation breaks one of these, has no interval, or when an event kind a
# Connection keeps has no automation that maps it. It is refused too when one could never fire: a create of a keyed Type
# not at that Type's key, a scope its identity may not change, or a Connection that sets it off filed in nothing in its scope.
# A package's own Collection is where its automations work: the install gives the identity change on it, and files there the
# Connections that set them off.


# ── View · how records are seen ────────────────────────────────────────────────────────────────────────────────────────
# A Type's View is one read of its records: drawn as a page for people, returned by open for agents. It comes from the package
# that owns the Type. Base has no Type to draw, and substrate has no page: no app draws it.


# ── Tools · what an agent may call, and when ───────────────────────────────────────────────────────────────────────────
# Every MCP tool comes from a package; the core offers each one while the agent's open record fits it. Base gives what
# every package shares: the tools an agent starts with, and the one way out of substrate. A tool the core cannot yet run as
# declared (it reads no on, when or opens, fills no $open, and its own whoami and search come first) is carried
# in the release and written nowhere; the install's report lists it as held. The reads below (OpenByKey, ReadRevision, ReadMany,
# Find, Walk, Count, Watch) run on the core's read operations.
class Whoami(Tool):
    """Who you are: your identity and the groups you belong to."""
    steps = [do.whoami()]


class Search(Tool):
    """Find records by the words in them. Returns ids you can open."""
    words = Field(max=200, required=True)
    steps = [do.search(q=arg.words)]


class Open(Tool):
    """Open a record to work on it. The tools for that record are then offered to you."""
    record_id = Ref(Node, required=True)
    opens = True
    steps = [do.get(id=arg.record_id)]


class OpenByKey(Tool):
    """Open a record by its key: one of your own keys, or a key in a group's key space (space: the group's id). The tools for
    that record are then offered to you. A key that names nothing you may read answers as missing."""
    key = Field(max=200, required=True)
    space = Ref(Node, note="a group's id: read that group's key space instead of yours")
    opens = True
    steps = [do.get(key=arg.key, space=arg.space)]


class ReadRevision(Tool):
    """A record's body as it was at an earlier revision. Only for a record you may change; anyone else gets it as missing."""
    record_id = Ref(Node, required=True)
    rev = Field(integer=True, min=1, required=True, note="the revision to read")
    steps = [do.get(id=arg.record_id, rev=arg.rev)]


class ReadMany(Tool):
    """Several records in one call, at most 50, by id, in the order given. One you may not read comes back in missing; what
    did not fit the answer comes back in unread, to ask again."""
    record_ids = Field(many=True, required=True, note="record ids, at most 50")
    steps = [do.get_many(ids=arg.record_ids)]


class Find(Tool):
    """Records by kind, by the words in them and by conditions on their fields, newest first, 50 at a time. Pass back the
    cursor to read on. Returns ids you can open."""
    kind = Field(max=100, note="a Type's name")
    words = Field(max=200)
    where = Field(shape={}, note="{all|any: [{path: record.<field>, op, value}]}; ops eq ne lt le gt ge in contains starts_with exists missing")
    cursor = Field(max=4000, note="the cursor the last answer gave")
    steps = [do.find(kind=arg.kind, q=arg.words, where=arg.where, cursor=arg.cursor, lim=50)]


class Walk(Tool):
    """From a record, follow its links of one kind (out, or in), up to depth steps, through records you may read."""
    record_id = Ref(Node, required=True)
    link_kind = Field(max=100, required=True, note="a link kind's name or number")
    direction = Field(values=["out", "in"])
    depth = Field(integer=True, min=1, max=5)
    steps = [do.walk(node=arg.record_id, kind=arg.link_kind, dir=arg.direction, depth=arg.depth)]


class Count(Tool):
    """How many links of one kind a record has (in by default, or out) whose other end you may read."""
    record_id = Ref(Node, required=True)
    link_kind = Field(max=100, required=True, note="a link kind's name or number")
    direction = Field(values=["in", "out"])
    steps = [do.count(node=arg.record_id, kind=arg.link_kind, dir=arg.direction)]


class Watch(Tool):
    """Wait up to 25 seconds for new facts on the records you name, or on any you may read. Pass back the cursor to go on with
    nothing lost and nothing twice; with no cursor it starts now."""
    record_ids = Field(many=True, note="record ids; none: every record you may read")
    cursor = Field(max=4000, note="the cursor the last answer gave")
    steps = [do.stream(nodes=arg.record_ids, cursor=arg.cursor, wait=25)]


class Rebuild(Tool):
    """Rebuild the open substrate record as a new record that fits its Type. The new record supersedes the old one and is
    opened; the old one stays read-only until the install marks it elaborated."""
    on = Node
    when = [it.facts.substrate.stage == "substrate"]
    opens = True
    body = Field(shape={}, required=True, note="the new record, its kind the Type it must fit")
    steps = [do.create(as_="new", body=arg.body),
             do.link(Supersedes, frm="new", to=it)]   # Supersedes is declared in package.py, read with this file  # noqa: F821


class Merge(Tool):
    """Merge another record of the same Type into the open one: the open record supersedes it, and the other says what it was
    merged into. It needs the right to change both; a record is never merged into itself."""
    on = Node
    other = Ref(it, required=True)
    steps = [do.link(Supersedes, frm=it, to=arg.other),   # Supersedes is declared in package.py, read with this file  # noqa: F821
             do.fact(on=arg.other, body={"kind": "merged", "into": it})]


class LearnedAbout(Tool):
    """Write down one thing learned about a record (a person, a company, anything), with the meeting, email thread or page it
    came from and when, for your group only: a GroupNote About the record. Someone who sees the record from another group (a
    member of a shared space) never sees it. For what everyone who sees the record should see, use learned_for_all. What we
    know about a record is these notes and facts, never a field."""
    record = Ref(Node, required=True, note="the id of the record it is about")
    text = Field(max=2000, required=True, note="one plain statement")
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page: its id or link")
    at = Field(max=40, required=True, note="when it was said or written, ISO date or time")
    steps = [do.create(as_="note", body={"kind": "GroupNote", "text": arg.text, "learned_from": arg.learned_from, "at": arg.at}),
             do.link(About, frm="note", to=arg.record)]   # About is declared in package.py, read with this file  # noqa: F821


class LearnedForAll(Tool):
    """Write down one thing learned about a record as a fact on the record itself: everyone who sees the record sees it, in
    every group it is shared with (another group in a shared space too), and a fact cannot be taken back from a reader. Use only
    for what is public or meant for everyone; the default is learned_about, kept to your group."""
    record = Ref(Node, required=True, note="the id of the record it is about")
    text = Field(max=2000, required=True, note="one plain statement")
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page: its id or link")
    at = Field(max=40, required=True, note="when it was said or written, ISO date or time")
    steps = [do.fact(on=arg.record, body={"kind": "learned", "text": arg.text, "learned_from": arg.learned_from, "at": arg.at})]


class NoteForUs(Tool):
    """Write down one thing learned about a record (a person, a company, anything) for your group only, with where it came from
    and when: a GroupNote About the record. Someone who sees the record from another group (in a shared space) never
    sees it. Use learned_for_all only for what everyone who sees the record should see."""
    record = Ref(Node, required=True, note="the id of the record it is about")
    text = Field(max=2000, required=True, note="one plain statement")
    learned_from = Field(max=500, required=True, note="the meeting, email thread or page: its id or link")
    at = Field(max=40, required=True, note="when it was said or written, ISO date or time")
    steps = [do.create(as_="note", body={"kind": "GroupNote", "text": arg.text, "learned_from": arg.learned_from, "at": arg.at}),
             do.link(About, frm="note", to=arg.record)]   # About is declared in package.py, read with this file  # noqa: F821

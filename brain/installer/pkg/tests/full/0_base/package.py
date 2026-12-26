"""Base · the words the packages of this folder share: links, audiences, acts, what an install leaves behind, and plain tools."""
from pkg import (Act, Audience, Collection, Field, LinkKind, List, Node, NodeFact, Package, Ref, Shape, Tool, arg, do, it)


# ---- links ----------------------------------------------------------------------------------------------------------------------
class WorksAt(LinkKind):
    """A person works at a company."""
    code = 102


class About(LinkKind):
    """A record concerns another."""
    code = 103


class Attended(LinkKind):
    """A person was in a meeting."""
    code = 105


class Supersedes(LinkKind):
    """A record takes the place of an older one."""
    code = 113


class In(LinkKind):
    """A record is kept on a page."""
    code = 133


class With(LinkKind):
    """The other side of a piece of work."""
    code = 134


class Within(LinkKind):
    """A topic lies within a wider one."""
    code = 162


class PartOf(LinkKind):
    """A part of a whole."""
    core = ["in", "owned_by"]


class Filed(LinkKind):
    """Filed in a collection."""
    core = ["in"]


# ---- audiences and acts ------------------------------------------------------------------------------------------------------------
class ThePerson(Audience):
    """The one person who holds the record."""
    text = "the person"
    rank = 1


class TheGroup(Audience):
    """Everyone in the group that holds the record."""
    text = "the group"
    rank = 2


class SharedWith(Audience):
    """Those the record was shared with: they read it, never change it."""
    text = "those it is shared with"
    rank = 3
    changes = False


class Everyone(Audience):
    """Everyone on the brain: they read it, never change it."""
    text = "everyone"
    rank = 4
    changes = False
    holder = "all"


class Erase(Act):
    """A record's content is removed for good."""
    needs = "owner"


class Send(Act):
    """A message goes to someone."""
    needs = "review"


class Spend(Act):
    """Money is spent."""
    needs = "owner"


class Publish(Act):
    """Something is put where anyone may read it."""
    needs = "review"


# ---- records -----------------------------------------------------------------------------------------------------------------------
class Named(Node):
    """A record with a name."""
    name = Field(max=160, required=True)
    about = Field(max=2000, note="what it is, in a line or two")
    sources = Field(max=500, many=True, note="where its content came from")

    class Meta:
        abstract = True


class Packages(Collection):
    """The installed packages, one record each."""


class SidebarEntry(Shape):
    """One line of the sidebar."""
    label = Field(max=60, required=True)
    kind = Field(max=80)
    reads = Field(max=200)
    icon = Field(max=40)
    rank = Field(integer=True, min=1, max=99)
    under = Field(max=40, note="the part of the sidebar it sits in")
    fixed = Field(boolean=True)
    last = Field(boolean=True)
    hide_empty = Field(boolean=True)
    order = Field(max=64)
    columns = Field(max=64, many=True)
    view = Field(shape={})


class SidebarSection(Shape):
    """The entries one package adds to the sidebar."""
    section = Field(max=60, required=True)
    entries = List(SidebarEntry, required=True)


class Expect(Shape):
    """Something the package expects to go on happening, and how often."""
    what = Field(max=40, required=True)
    name = Field(max=200, required=True)
    every = Field(note="seconds")
    tier = Field(max=40)


class AudienceGets(Shape):
    """What one audience gets from the package."""
    name = Field(max=80, required=True)
    id = Field(max=80)
    gets = Field(max=400, many=True)
    signup = Field(max=80)
    run_by = Field(max=80)


class Installed(Node):
    """One installed package: its version, its release and what it adds to the sidebar."""
    package = Field(max=80, required=True)
    release = Field(max=80, required=True)
    version = Field(max=40, required=True)
    digest = Field(max=80, required=True)
    sidebar = List(SidebarSection)
    expects = List(Expect)
    audience = Field(max=80)
    audiences = List(AudienceGets)
    declares = Field(shape={}, note="the keys it declares to the core")
    provides = Field(max=200, many=True)


class ViewWords(Node):
    """A package's own words for another package's Type, drawn where its Collection is seen."""
    on = Field(max=80, required=True, note="the key of the Type it words, such as type:Session")
    role = Field(max=64, note="the field whose value picks a block of layers")
    tree = Field(shape={})
    page = Field(shape={})
    layers = Field(shape={})
    package = Field(max=80, required=True, note="written by the install")
    layer = Field(integer=True, note="written by the install: the lower layer is drawn first")

    class Meta:
        written_by = "install"


# ---- facts any record may carry --------------------------------------------------------------------------------------------------
class Learned(NodeFact):
    """Something said about the record, and where."""
    text = Field(max=2000, required=True)
    learned_from = Field(max=500, required=True, note="the meeting, thread or page it came from: its id or link")
    at = Field(max=40, required=True, note="when it was said, as an ISO date or time")


class Merged(NodeFact):
    """The record was merged into another."""
    into = Field(max=40, required=True, note="the id of the record it was merged into")


class Substrate(NodeFact):
    """Where a record made before its Type stands on the way to fitting it."""
    stage = Field(values=["substrate", "elaborated", "marked for deletion"], required=True)
    why = Field(max=300, many=True, note="what does not fit, or what superseded it")

    class Meta:
        written_by = "install"


# ---- tools that read ----------------------------------------------------------------------------------------------------------------
class Whoami(Tool):
    """Who is asking."""
    steps = [do.whoami()]


class Open(Tool):
    """Read a record by its id and open it."""
    record_id = Field(max=40, required=True)
    opens = True
    steps = [do.get(id=arg.record_id)]


class OpenByKey(Tool):
    """Read a record by its key and open it."""
    key = Field(max=300, required=True)
    space = Field(max=40)
    opens = True
    steps = [do.get(key=arg.key, space=arg.space)]


class ReadMany(Tool):
    """Read several records by their ids."""
    record_ids = Field(max=40, many=True, required=True)
    steps = [do.get_many(ids=arg.record_ids)]


class ReadRevision(Tool):
    """Read a record as it was at a revision."""
    record_id = Field(max=40, required=True)
    rev = Field(integer=True, min=1, required=True, note="the revision to read")
    steps = [do.get(id=arg.record_id, rev=arg.rev)]


class Find(Tool):
    """Find records by kind, words and conditions."""
    kind = Field(max=80)
    words = Field(max=200)
    where = Field(shape={})
    cursor = Field(max=200)
    steps = [do.find(kind=arg.kind, q=arg.words, where=arg.where, cursor=arg.cursor, lim=50)]


class Search(Tool):
    """Search every record's text."""
    words = Field(max=200, required=True)
    steps = [do.search(q=arg.words)]


class Walk(Tool):
    """Follow a record's links of one kind."""
    record_id = Field(max=40, required=True)
    kind = Field(max=20, required=True)
    direction = Field(values=["in", "out"], required=True)
    steps = [do.walk(node=arg.record_id, kind=arg.kind, dir=arg.direction)]


class Count(Tool):
    """Count a record's links of one kind."""
    record_id = Field(max=40, required=True)
    kind = Field(max=20, required=True)
    direction = Field(values=["in", "out"], required=True)
    steps = [do.count(node=arg.record_id, kind=arg.kind, dir=arg.direction)]


class Watch(Tool):
    """Wait for the next change on some records."""
    record_ids = Field(max=40, many=True, required=True)
    cursor = Field(max=200)
    steps = [do.stream(nodes=arg.record_ids, cursor=arg.cursor, wait=25)]


# ---- tools that write ---------------------------------------------------------------------------------------------------------------
class LearnedAbout(Tool):
    """Keep something said about a record, with where it was said."""
    record_id = Ref(Node, required=True)
    text = Field(max=2000, required=True)
    learned_from = Field(max=500, required=True)
    at = Field(max=40, required=True)
    steps = [do.fact(on=arg.record_id, body={"kind": "learned", "text": arg.text, "learned_from": arg.learned_from, "at": arg.at})]


class Rebuild(Tool):
    """Write the open substrate record again as one that fits its Type; the new record supersedes the old."""
    on = Node
    when = [it.facts.substrate.stage == "substrate"]
    opens = True
    body = Field(shape={}, required=True)
    steps = [do.create(as_="new", body=arg.body), do.link(Supersedes, frm="new", to=it)]


class Merge(Tool):
    """Merge another record of the same Type into the open one."""
    on = Node
    other = Ref(it, required=True, note="the id of another record of the open record's Type")
    steps = [do.link(Supersedes, frm=it, to=arg.other), do.fact(on=arg.other, body={"kind": "merged", "into": it})]


package = Package("Base", "1.1.0")

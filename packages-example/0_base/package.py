"""Base · the words every package of a brain shares.

A thing belongs here only if two packages would otherwise have to agree on it in private: how records are linked, who may see
them, and the record each installed package leaves behind. The installer reads several of these by name (Installed, Packages,
Substrate, Supersedes), so no package installs without Base.
"""
from pkg import Act, Audience, Collection, Field, LinkKind, List, Node, NodeFact, Package, Shape


# ---- links: one code, one meaning, in every package ---------------------------------------------------------------------------
class WorksAt(LinkKind):
    """A person works at a company."""
    code = 102


class About(LinkKind):
    """A record concerns another: a deal its company, a meeting the deal it was held for."""
    code = 103


class Attended(LinkKind):
    """A person was in a meeting."""
    code = 105


class Supersedes(LinkKind):
    """A record takes the place of an older one."""
    code = 113


class With(LinkKind):
    """The other side of a piece of work: a deal's contact."""
    code = 134


class PartOf(LinkKind):
    """A part of a whole."""
    core = ["in", "owned_by"]


class Filed(LinkKind):
    """Filed in a collection. Whoever may see the collection may see what is filed in it."""
    core = ["in"]


# ---- audiences and acts ----------------------------------------------------------------------------------------------------------
class ThePerson(Audience):
    """The one person who holds the record."""
    text = "the person"
    rank = 1


class TheGroup(Audience):
    """Everyone in the group that holds the record."""
    text = "the group"
    rank = 2


class SharedWith(Audience):
    """The people and groups the record was shared with. They read it and never change it."""
    text = "those it is shared with"
    rank = 3
    changes = False


class Everyone(Audience):
    """Everyone who can reach this brain. They read it and never change it."""
    text = "everyone"
    rank = 4
    changes = False
    holder = "all"


class Publish(Act):
    """Something leaves the brain for people outside it."""
    needs = "review"


# ---- the record most Types extend ----------------------------------------------------------------------------------------------
class Named(Node):
    """A record with a name."""
    name = Field(max=200, required=True)
    about = Field(max=2000, note="what it is, in a line or two")
    sources = Field(max=500, many=True, note="where its content came from")

    class Meta:
        abstract = True


# ---- what an install leaves behind -----------------------------------------------------------------------------------------------
class Packages(Collection):
    """The installed packages, one record each."""


class SidebarEntry(Shape):
    """One line of the sidebar: the list of a kind."""
    label = Field(max=60, required=True)
    kind = Field(max=80)
    reads = Field(max=200)
    icon = Field(max=40)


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
    """One installed package: its version, its release and what it adds to the sidebar. Written by the install."""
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


class Substrate(NodeFact):
    """Where a record made before its Type stands on the way to fitting it."""
    stage = Field(values=["substrate", "elaborated", "marked for deletion"], required=True)
    why = Field(max=400, many=True)

    class Meta:
        written_by = "install"


package = Package("Base", "1.0.0")

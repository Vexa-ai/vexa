"""pkg.sdk · the words a package.py imports from pkg.

A package.py is never run: read/package.py reads it as a syntax tree. These names exist so an editor, and Python itself, can check the
file. Each word's docstring says what it means; READERS in words/readers.py say what reads it.

    from pkg import Node, Field, List, Access, Package
    from base import Named, TheGroup, ThePerson

    class Story(Named):                  # a Type: a record kind, built on Node or on another Type
        '''A numbered record.'''      # the docstring is the Type's about
        number = Field(max=8, required=True)
        words = List(Said, required=True)
        access = Access(see=TheGroup, change=ThePerson)

    package = Package("Sample", "1.0.0", uses={"Base": "^1.0", "Shell": "^1.0"})
"""
__all__ = ["Colors", "Words", "Seeded", "text_file", "Node", "Field", "List", "Ref", "Relation", "Reverse", "Access", "Shape", "NodeFact", "LinkKind", "Collection", "Audience", "Act",
           "Flow", "Stage", "Move", "Connection", "Automation", "Mapping",
           "record", "prev", "fact", "answer", "failure", "copy", "seed", "own_identity", "exists", "missing", "past", "future", "isin",
           "contains", "starts_with", "create_on", "change_on", "fact_on", "end_on", "unlink_on", "every", "daily",
           "Tool", "do", "arg", "it", "now", "field", "keyed", "keyed_by", "period", "View", "each", "links", "facts", "at", "view", "ui", "connection", "row", "mine", "own", "total", "older", "Component", "Text", "Items", "Type", "Entry", "Columns", "PagePart", "HomeBox", "Declaration", "Group", "Grant", "StepTemplate", "Param", "Package", "Key"]


# ── Shape: what can exist ──────────────────────────────────────────────────────────────────────────────────────────────────

class Node:
    """The core's record. Its id, revision, facts, links and grants are the core's, so it declares nothing. A Type built on
    it, or on another Type, inherits every field; a child adds and tightens (a shorter max, fewer values), never loosens."""


class Field:
    """One field: Field(max=80, required=True, values=[...], many=True, note="..."). A field whose name is a Python word
    gets its name as the first argument: Field("from", max=200). text= says why a text field is text: "source" (someone's exact
    words), "written" (the text is the thing itself) or "why" (a reason nobody can compute, at most 300 characters)."""
    def __init__(self, name=None, **spec): pass


class List:
    """A field holding a list of a Shape's values: List(Said)."""
    def __init__(self, shape, **spec): pass


class Ref:
    """A field holding the id of a record of a Type: Ref(Story)."""
    def __init__(self, type, **spec): pass


class Relation:
    """A graph traversal, never a body field. Used by links(it, Type.member) and do.link(Type.member, ...)."""
    def __init__(self, target, *, via): pass


class Reverse:
    """Incoming traversal of another type's Relation. Does not create a second edge."""
    def __init__(self, relation): pass


class Shape:
    """What a field holds, as a class: a value inside a record, never a record of its own. It holds Field, List and Ref lines."""


class NodeFact:
    """A kind of fact any record may carry, whatever its Type. Base only. Meta `written_by = "install"` when only the
    install may write it. The fact's kind is the class name in lower case."""


class LinkKind:
    """A link kind, by its code: `class PartOf(LinkKind): code = 109`. Base only, so a code means one thing everywhere."""


class Collection:
    """A collection records are filed in: `class Packages(Collection): pass`. Base's are everyone's; any other package's are
    its own, under its folder. `key = "meetings:listed"` adopts the running brain's record at that key in place. `space = Writers`
    (a Group declared here or imported) keys it in that Group's key space: the install makes it there, and a scope or inside
    that names it resolves to that id, so no package writes the id. `each = True`: every group that uses the package keeps its own; what is
    filed in one is seen in that group alone. The tool says which group, from what the person named: do.link(Filed, frm="new", to="@seed:collection:<folder>/<name>", at=arg.group).
    A do.find in it says which the same way: in_=..., at=arg.group. The word is settled by the first record in the collection."""


class Group:
    """A group the package makes and holds: `class Writers(Group): key = "meetings:group"; name = "Meetings"`. key adopts
    the running brain's record in place (else group:<folder>/<name>). Persons join by their own consent or the operator's
    press, never by the package. `members = ["@automation"]`, the one token, puts THIS package's own automation identity in
    it (an automation that lists over the Group's key space must be its member): never another package's Group or a core
    access group, never with no automation identity; a record the package owns, ended when the token is dropped and
    when the package ends. Read by pkg/words/group.py."""


# ── Access: who sees and changes ───────────────────────────────────────────────────────────────────────────────────────────

class Audience:
    """Who a rule names: text, and a rank from narrow to wide. `changes = False` for an audience that may see but never
    change. Base only."""


class Access:
    """Who may see and who may change a Type's records: Access(see=TheGroup, change=ThePerson), each one of Base's
    Audiences. Change is never wider than see."""
    def __init__(self, see=None, change=None): pass


class Grant:
    """Who holds which right on a record the package brings: `grants = [Grant("everyone", "see")]` on a Seeded,
    `[Grant("own automation", "member")]` on a Group, `[Grant("automations:<folder>", "see")]` on a Collection, where
    `Grant("group:<Class>", "see" or "change")` also names a Group of the same package. The object is the class it stands in. The words
    public, members and readers say the same; a class uses one or the other."""
    def __init__(self, holder, right): pass


class Act:
    """A kind of act with consequences outside the brain, and the least it needs: `class Erase(Act): needs = "owner"`.
    Base only."""


# ── Shape: stages, outside services (pkg/words/flow.py, pkg/words/connection.py) ──────────────────────────────────────────────────────

class Flow:
    """The stages a record moves through, and who moves it (pkg/words/flow.py). A Type is put on a Flow with `flow = <the Flow>`.

        class Review(Flow):
            '''A thing reviewed before it goes out.'''
            draft = Stage("active", start=True, stall=48)
            out = Stage("resting")
            gone = Stage("final")
            note = Field(max=200, edit=["draft"])
            send = Move(frm="draft", to="out", act=Publish)
            drop = Move(frm=["draft", "out"], to="gone", who=TheGroup)
    """


class Stage:
    """A stage of a Flow: Stage("active" | "resting" | "final", start=True, stall=<hours, active only>)."""
    def __init__(self, kind, **spec): pass


class Move:
    """A move of a Flow: Move(frm=<stage or stages>, to=<stage>, who=<a Base Audience>, act=<a Base Act>)."""
    def __init__(self, **spec): pass


class Connection:
    """An outside service a package declares, reached only through the broker (pkg/words/connection.py): its host, how it signs
    in, its calls and its webhooks, as broker.v1 reads them; `interval` (seconds) is how often it is expected to answer, and
    `events` the event kinds it keeps, each turned into records by an Automation of the package."""


# ── Behaviour: automations run by the core's worker (pkg/words/automation.py) ────────────────────────────────────────────────────

class Automation:
    """A trigger and steps, compiled to automation.v1 and checked by the core's own checker at build. `interval` (seconds) is
    how often it is expected to run."""


class Mapping:
    """How an outside answer becomes facts: mapping.v1, checked by the core's own checker at build."""


def _call(*args, **kwargs): pass


copy = seed = own_identity = exists = missing = past = future = isin = contains = starts_with = _call
create_on = change_on = fact_on = end_on = unlink_on = every = _call


def daily(clock, zone="UTC", days=None, retry=None, for_each=None):
    """A schedule at one local time of the day: daily("04:20") runs at 04:20 UTC, daily("09:00", zone="Europe/Lisbon", days=[1, 2,
    3, 4, 5]) at nine on weekdays there (Monday 1 to Sunday 7). Compiled to automation.v1's {daily, zone, days?, retry?, for_each?};
    its expected interval is a day, or with days the longest gap between two of them"""


class Key:
    """One record key, written once at the top of package.py and called with the key's value wherever a step names the record:

        CHARGE = Key("billing:group", "charge")
        do.set_field(on=CHARGE(copy(fact.body.data.meeting.id)), ...)

    NAME(value) is read as {"key": value, "space": seed("<group key>"), "prefix": "<prefix>"}, with "via" and "by" after them
    when given (on Key or on the call, never on both; by may be own_identity()). Only `NAME = Key("<group key>", "<prefix>", via=?, by=?)` at the top
    level, with literal text; read/templates.py expands each call before anything else reads the file, so the compiled release is the
    one the written-out dict makes."""
    def __init__(self, space, prefix, via=None, by=None): pass

    def __call__(self, value, via=None, by=None): pass


# ── Behaviour: tools for agents (pkg/words/tool.py) ─────────────────────────────────────────────────────────────────────────────

class Tool:
    """A tool for agents, offered while it fits what the agent has open. How it is written: pkg/words/tool.py."""


def now(days=None, minutes=None):
    """The time a step runs, by the server's own clock: now() is {"now": "time"}; now(days=N) and now(minutes=N) are that far
    ahead ({"now": "time", "plus_days": N} | {..., "plus_minutes": N}), N a whole number, at least 1, one unit only. In an
    Automation's values and a Tool's step values (a Tool's: now() and now(minutes=N)). Read by pkg/read/values.py now_value."""


def field(name):
    """A field of the record a Tool's do.edit changes, read at the revision the edit writes over: field("text") is
    {"$field": "text"}, null when the record has none. Only inside that edit's set, expect or check, alone or as an arg of an op tree
    ({"op": "replace", "args": [field("text"), arg.old, arg.new]}: the automations' ops, core/api/language/ops). One
    top-level name: no path, no link, no other record. Read by pkg/words/tool.py."""


def keyed(*inputs):
    """A Tool's create keyed by its inputs: do.create(as_="r", key=keyed(arg.campaign, arg.step, arg.person), body=...) makes one
    record per distinct values of those inputs; a second call with the same ones finds it. Each input is declared on the Tool and
    required. Never with own_key. Read by pkg/words/tool.py.
    In an Automation only keyed(period) or keyed("<text>", period), under an every() trigger of whole minutes:
    do.create(in_=Jobs, key=keyed("merge-duplicates", period), body=...) makes one record per schedule slot, keyed
    "merge-duplicates:2026-12-17T00:00Z" (automation.v1 rule 28). Read by pkg/words/automation.py."""


period = None
"""In an Automation under every(): the start of the schedule slot the run belongs to, UTC to the minute (2026-12-17T00:00Z), read
from the slot and not the clock, so a late or retried run of the slot gets the same value. Only as a create's key: key=period or
key=keyed("<text>", period); anywhere else it is refused (automation.v1 rule 28)."""


def keyed_by(input, path):
    """A Tool's create keyed by a field of the record an input names: key=keyed_by(arg.meeting, "vexa_id") makes one record per
    meeting's vexa_id. The input is a Ref, declared and required. Read by pkg/words/tool.py."""


class _Anything:
    """it.x, arg.x, do.create(...), ui.frame(...): read from the syntax tree, never run"""
    def __getattr__(self, name): return self
    def __call__(self, *args, **kwargs): return self
    def __eq__(self, other): return True
    __hash__ = object.__hash__


do = arg = it = row = _Anything()
record = prev = fact = answer = failure = _Anything()      # paths an automation reads: the trigger record, its body before, the fact


class StepTemplate:
    """A named list of steps with parameters, one package's, used by any package that uses it: do.use(T, <param>=<value>, ...)
    in a Tool's, an Automation's or another template's steps, replaced at load by T's steps with its parameters filled in.
    Imported the way a Type is (from jobs import MakeAgentJob). Data and one constructor: nothing is compiled for it.

        class MakeAgentJob(StepTemplate):
            '''a waiting AgentJob About a record'''
            title = Param()
            handle = Param(default="job")
            steps = [do.create(as_=handle, body={"kind": "AgentJob", "title": title, "how": f"Follow the {title} practice."})]

    Read by pkg/read/templates.py."""


class Param:
    """A parameter of a StepTemplate: Param() is required; Param(default=<value>) is optional, and Param(default=None) leaves
    out the keyword or dict entry it fills when it is not given, or given None. None given to any other parameter is refused. A
    step whose positional argument is a Param(default=None) left out is left out whole; a dict entry **<param> spreads the dict it
    is given. A default may name a parameter declared before it: job = Param(default=title). Param(default=None, tool=True) is
    left out in an Automation, but a Tool's do.use must give it (refused at compile otherwise)."""
    def __init__(self, default=None, tool=False): pass


# ── View: how records are seen (pkg/words/view.py, pkg/words/screen.py) ────────────────────────────────────────────────────────────

class View:
    """A Type's view: one read, and the page people see it on. Agents get the same read."""


def each(items, **pick): pass
def connection(name, call, **how): pass   # a View read through a Connection call, bound to one record (pkg/words/view.py)
def total(record, link_kind, dir="in", field=None, of=None): pass   # a View read of the core's sum: field summed over the records linked to this one (pkg/words/view.py)
def own(**fields): pass   # a View read of the signed-in viewer's own record, one row (pkg/words/view.py)
def mine(account, kind, **fields): pass   # a View read of the viewer's own account collection, one row per record (pkg/words/view.py)
def links(record, link_kind, dir=None, kind=None): pass
def older(time, span, default=False): pass   # a View read: true when the time is more than span seconds before now (pkg/words/view.py)
def facts(record, *kinds): pass


at = view = ui = _Anything()


class Component:
    """A component a page may name. The Shell declares them: pkg/words/screen.py."""


class Entry:
    """A sidebar entry the package lists: label, and one of kind = <a Type of this package> or reads = "waiting" | "shared" |
    "settings"; optional fixed = True (shown wherever the package is available), last = True (at the end), hide_empty = True,
    icon = <one of the Shell's icons> (else the Type's Meta icon, else "default"), under = <the id of one of the
    app's top places, as the Shell names them> (else under Settings).
    A Type with a page and no Entry is listed under a made-up plural. Read by pkg/words/screen.py."""


class Columns:
    """An extension point: joined columns a package adds to another package's list (Custom extends App; App never names Custom;
    each layer names only layers below it): entry = <an Entry of a package this one uses, imported>; joined = {kind, by, match, columns}, written as an
    Entry's view.joined (kind: a Type of this package or one it uses). Compiled to one Contribution record (the Shell's Type,
    slot "columns", on the Entry's type:<kind>), filed in this package's Setup: ending the package ends the record. The merged
    list, the target's own joined columns and every contribution, holds at most 6, each key once. Read and compiled by
    pkg/words/extension.py."""


class PagePart:
    """An extension point: sections a package adds to another package's record page (Custom extends App; App never names
    Custom): on = <a Type of a package this one uses, imported,
    that has a View>; its read fields as a View's (each(...), links(...), facts(...), it.<field>, ...); kids = [ui.section(
    title="...", ...), ...]: titled sections only, view.<field> naming this part's own read. Compiled to one Contribution
    record (slot "section", on type:<Type>), filed in this package's Setup: ending the package ends the record. A section's title
    is unique on the merged page, the target's own sections and every contribution. Read and compiled by
    pkg/words/extension.py."""


class HomeBox:
    """An extension point: a box a package adds to the Shell's home page, as data. kind = <a Type of this package or one it uses,
    imported>; title = "..."; and, each may be left out: where = <a predicate.v1 condition over record.*, as GET /v1/find takes>,
    number = "count" or {"sum": "<a number field>", "label": "..."}, split = "<a field>" (one press per value, each with its count),
    rows = {"lim": 1..5, "order": "<one of the Type's list orders>", "-" before it Z to A, "right": ["<field>", ...]}, rank = 0..999 (after the Shell's own
    boxes, lowest first), view = {"label": "...", "hides": ["<a home box key>", ...]} (a home view preset). Its key on the home is the
    class name in small letters. The box opens the list of kind, a row its record; it names no address. Compiled to one
    Contribution record (the Shell's Type, slot "home", on page:home), filed in this package's Setup: ending the package ends the
    record. At most HOME_PER_PACKAGE a package and HOME_MAX on the home, each key once. Read and compiled by
    pkg/words/extension.py."""


class Seeded:
    """One record a package seeds: kind = <a Type it declares or uses>, inside = <one of its own Collections>, body = {its fields};
    once = True: written by the first install only, never edited by a later one (a record the person then steers, a practice).
    owns = ["<field>", ...] (with once): the fields the package keeps writing: a later install whose body changes one of them
    writes it as the package's new default (a practice's base), one version on, "Vexa updated the default", and the rest stays
    the person's. It overwrites what is there, so own only a field that is the package's alone: a practice's base is, since the
    person teaches the job with rules (JobRule records About it), never by editing base.
    Granted to no one: who may see the Collection sees it. public = True (never with once): that one record is seen by everyone
    (see ["all"]), such as a page web.host serves to anyone; a later install that drops the word or the record ends that see.
    Read, checked and written by pkg/words/record.py."""


def text_file(path):
    """In a Seeded body: the text of a file in the package (listed in Package(files=...)), read at build."""


class Words:
    """The words a package itself puts on screen, one class per package: each label a short string of one or two words, plus the
    marks missing (str), times (str), arrows (up, down) and dates (locale, day, dayThisYear, time, join). Compiled to
    contracts/words.json. Read by pkg/words/screen.py."""


class Colors:
    """The Shell's colour tokens, one declaration, in the Shell only: name = ("#light", "#dark") (6 or 8 hex digits; _ is - in
    CSS), and contrast = [("fg", "bg", ratio), ...], checked in both themes at compile. Compiled to contracts/colors.json and
    ui/colors.css (custom properties, light on :root, dark on :root.shell-dark). Other packages use the tokens, never declare them."""


class Text:
    """A text prop of a Component: Text(required=True, values=[...])."""
    def __init__(self, **spec): pass


class Items:
    """A list-of-rows prop of a Component: Items("label", "value", required=True)."""
    def __init__(self, *fields, **spec): pass


class Type:
    """A prop of a Component that names a Type by its class: Type(flow=True, required=True) when it must be on a Flow."""
    def __init__(self, **spec): pass


class Declaration:
    """One key the package declares to the core, read from its Setup once landed on "all":
    `class Depth(Declaration): key = "core.depth"; value = 1`. A key belongs to one package; the core refuses a landing that
    declares a key another landed Setup holds. Read by pkg/words/record.py."""


# ── Change: how a package comes in ─────────────────────────────────────────────────────────────────────────────────────────

class Package:
    """One package: its name, its version, the packages it uses ({name: range}), and the files it carries as they are."""
    def __init__(self, name, version, uses=None, files=()): pass

"""The words a Package is written in.

    from installer.words import Field, Kind

    class Memo(Kind):
        '''A short note to the whole Group.'''
        name = Field(max=80, required=True)

A Package is never run: read/ reads its files as text. This file is there so that an editor knows the words, and it is the one list of
them: what a class here names is all that a class built on it may say. One that is marked `_free` may have lines of its own beside.

How a value is written, wherever one is asked for:

    record.state, arg.title, answer.id        what stands there when the work is done
    node                                      the id of the Node this is about: the open one, or the one that changed
    a == b, !=, <, <=, >, >=, in, not in      a comparison. `and`, `or`, `not` and `x if c else y` too
    a + b, -, //, %                           whole numbers. `*` only between two that are written out: 90 * 86400
    f"{record.name}, done"                    a text put together
    exists(record.due), now_plus(3600)        any other operation that stands below. What each does says shared/contracts/language
    Author, Author.books, BOOKS               a word of this Package, or of one it uses

A value that is used twice gets a name in capitals, THIS_AUTHOR = .., in the file or imported from another.

Where a name is also one of Python's, it ends in "_": from_, as_, map_, filter_, len_. So does a line of your own that has the name of a
line of the word: `when_ = Field(..)` is the input `when` of a Tool.
"""


class _Anything:
    """record.x, do.make(...): any name, any call"""
    def __getattr__(self, name): return self
    def __call__(self, *given, **named): return self


def _said(*given, **named): pass


# ---- The Package

class Package:
    """package = Package("Library", "1.2.0", uses={"Shelves": "^1.0"}), one line in package.py. `rules`: sentences for every agent that works with it"""
    def __init__(self, name, version, uses=None, rules=()): pass


# ---- What can exist

class Kind:
    """A Kind of Node. Its lines are its fields"""
    _free = "Field, Ref, Relation, Reverse"
    flow = None

    class Meta:
        strict = None                       # what does not fit is refused, not only counted
        stays = None                       # True: what such a Node says is never changed, by nobody. Who wants it otherwise makes another
        keep = turn = takes = leave = None  # how long, setting(X) too; how the old form and its links become the new; whose Nodes it takes over; "stay" or "go"
        written_by = None                   # ["SetBase"]: only these Tools write it
        retired_fields = None               # names fields once had, so that none gets another meaning


class Named:
    """A Kind that a person reads: it brings `name`, `about` and `sources`, and may write each of them otherwise"""


class NodeFact:
    """What a Fact of this name holds"""
    _free = "Field, Ref"


class Field:
    """Field(max=80, required=True, values=[...], many=True, integer=True, min=0, pattern="...", note="..."). In a Kind also html=True: the Brain keeps no
    text in it that loads from outside or holds another page. Field(time="day") 2030-01-31, "moment" 2030-01-31T10:00:00Z, "any" one of the two: no other text is kept there, but an
    empty one, and who calls a Tool is told how to write it"""
    def __init__(self, **more): pass


class Ref:
    """Ref(Author, required=True): the id of a Node of this Kind, Ref(Kind): of any"""
    def __init__(self, kind, **more): pass


class Key:
    """CHARGE = Key("group:billing/ledger", "charge"): CHARGE(answer.id) then names one Node wherever a step says it. `via`: not that Node, but
    the one its field names. `by`: only when this Account wrote it. CITY = Key("my_group", "city"): a name in the Group of
    whoever calls a Tool, and in an Automation in the own Group of the person by whose Grant it works"""
    def __init__(self, group, prefix, via=None, by=None): pass
    def __call__(self, value, via=None, by=None): return self


class Link:
    """The name of a link between two Nodes: a `code` from 100 to 999, or `core`, which of the Brain's own links it is made of"""
    code = core = None


class Relation:
    """authors = Relation(Author, via=WrittenBy): a link as a field of the Kind it begins at. Relation(Kind, via=About) leads to a Node of any Kind"""
    def __init__(self, kind, via): pass


class Reverse:
    """books = Reverse(Book.authors): the same link from its other end"""
    def __init__(self, relation): pass


# ---- What it goes through

class Flow:
    """The stages of a Node. Each Move becomes a Tool, unless a Tool of its own makes it"""
    _free = "Stage, Move, Field"


class Stage:
    """Stage("active", start=True): "active", "resting" or "final", where it ends"""
    def __init__(self, sort, start=False): pass


class Move:
    """Move(frm="open", to="done", by="FinishTask"). `by`: the Tool that makes this move"""
    def __init__(self, frm, to, by=None): pass


# ---- Who

class Collection:
    """Nodes that belong together. Who sees them is said by the Group where they stand, and not by it. `each`: every Group has its own"""
    key = name = each = None


class Group:
    """Where the Package's own Automations have a Right: `members = [own_identity()]`, and nobody else. Its Collections, its Mappings and the Connections they hear lie in it too.
    No person is in it, and whoever keeps the Group where the Package is installed limits the Package there"""
    key = name = text = members = None


# ---- What is done

class Tool:
    """What an agent or a person can do. Its text is what they read; its own lines are what they fill in"""
    _free = "Field, Ref"
    on = when = None              # which Kind is open (Kind: any), and what holds on it, for the Tool to be offered
    steps = None
    opens = takes = puts_down = None   # what it answers is then open; the job is taken; it is put down
    confirm = None                # only a person confirms it


class Steps:
    """Steps that Packages share: do.use(MakeErrand, title="Recap this call"). Its own lines are the places to fill"""
    _free = "Param"
    steps = None


class Param:
    """A place to fill. default=None: what it would fill is left out"""
    def __init__(self, default=None): pass


class Automation:
    """What is done by itself. Its text is its name. `on_fail`: Steps for when one of `steps` was refused or a service stayed silent; they read `failure.status`,
    "refused" or "failed", and `failure.reason`. `lies_in`: the Group of this Package in which it works, for what nobody else may
    see. It does not run where that Group and the one of its Node are apart"""
    lies_in = scope = trigger = when = steps = on_fail = None


class Mapping:
    """How the answer of a service becomes Nodes"""
    each = key = node = nodes = fields = max_items = next = per_person = carry = write = rules = None


class Connection:
    """An outside service. How it signs in and what may be asked stand in shared/contracts/broker. `events`: what it tells us
    by itself. A Package that brings one is installed for everybody"""
    name = title = host = auth = key_header = headers = grant_days = credential = sign_in = hook = calls = None
    events = None


class Setting:
    """A value that people may set, and `usual` until they do: a number, a text, True or False, a list of host names or of addresses. Its text is what it means. `least`,
    `most`: of a number. `own_value`: a Group may have its own, else one holds for the whole Brain. `risks`: what a change of it may do: cost "money"; "opens" something to
    others; take a "wall" down; or "none" of these"""
    usual = least = most = own_value = risks = None


do = _Anything()                                   # do.make(...): a step, by its name and its fields in shared/contracts/language
it = node = record = prev = fact = trigger = each = answer = steps = target = failure = rev = arg = caller = _Anything()
own_identity = own = keyed = linked = setting = text_file = _said
create_on = change_on = fact_on = end_on = every = daily = _said
exists = missing = past = future = contains = starts_with = coalesce = concat = join = split = replace = lower = len_ = _said
to_text = to_int = to_bool = to_time = first_link = plain_text = url_host = email_domain = now = now_plus = epoch = _said
map_ = filter_ = var = field = pluck = unique = flatten = compact = _said


# ---- What it brings along

class Files:
    """files = {"/app/start.js": "ui/start.js", "/app/ui/*": "ui/*"}: each is served at its address"""
    files = None


class Outline:
    """Many Nodes out of an indented text, a line each: name [key] = other name, other name | icon, or name [key]: a text. `lines`: text_file("world/mills.txt"). `under`: the Link from a line to the
    one it stands under. `body`: {"kind": Mill, "name": each.name, "code": each.key, "also": each.also, "icon": each.icon}, or a list of them, one for each step further in"""
    lines = under = body = None


class Declaration:
    """What the Package tells the core, by a key: `declaration` of shared/contracts/package"""
    key = value = None


WORDS = {name for name in dir() if not name.startswith("_")}

"""Feed · the package pkg's tests install on Base for its behaviour: a Type on a Flow, made from outside with its key; a
Connection with its webhook and calls; a Mapping; and the automations that turn the Connection's events into records."""
from pkg import (Field, Access, Collection, Flow, Stage, Move, Connection, Mapping, Automation, Tool, do, arg, it, fact, copy,
                 seed, isin, fact_on, every, Package)
from base import Named, TheGroup, Publish, PartOf


# ── Shape ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
class Review(Flow):
    """An item reviewed before it goes out."""
    draft = Stage("active", start=True, stall=48)
    out = Stage("resting")
    gone = Stage("final")
    note = Field(max=200, edit=["draft"])
    send = Move(frm="draft", to="out", act=Publish)
    pull = Move(frm="out", to="draft", who=TheGroup)
    drop = Move(frm=["draft", "out"], to="gone")


class Item(Named):
    """An item the feed sends, reviewed before it goes out."""
    uid = Field(max=64, required=True, note="the feed's own id")
    flow = Review
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        key = "uid"


class Feed(Connection):
    """An example feed."""
    name = "example-feed"
    host = "api.example.com"
    auth = "service"
    hook = {"path": "/hooks/example-feed", "signature": "webhook.v1", "keep": ["event_type", "id", "title"]}
    calls = {"items.list": {"method": "GET", "path": "/items", "args": ["offset"], "money": False}}
    interval = 3600
    events = ["item.created", "item.changed"]


# ── Behaviour ──────────────────────────────────────────────────────────────────────────────────────────────────────────
class Inbox(Collection): pass           # where the feed's items arrive: its automations' scope, which their identity may change


class FeedItems(Mapping):
    """The feed's own list, one Item per entry."""
    each = "items[*]"
    key = "id"
    node = {"in": Inbox, "kind": Item, "match": "uid"}
    fields = {"name": "title"}
    next = {"more": "has_more", "offset": "offset"}


class ItemArrives(Automation):
    """an event from the feed becomes its Item"""
    scope = Inbox
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == "example-feed", isin(fact.body.event_type, ["item.created", "item.changed"])]
    steps = [do.create(in_=Inbox, key={"key": copy(fact.body.id), "space": seed("operator:group"), "prefix": "item"},
                       body={"kind": "Item", "uid": copy(fact.body.id), "name": copy(fact.body.title), "stage": "draft"})]
    interval = 3600


class Reconcile(Automation):
    """the feed's own list read again, so a missed event is corrected"""
    scope = Inbox
    trigger = every(3600)
    steps = [do.request(connection=Feed, call="items.list", as_="self", mapping=FeedItems)]
    interval = 3600



# ── Tools ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
class AddPart(Tool):
    """Make the open Item a part of another record."""
    on = Item
    whole = Field(max=40, required=True)
    steps = [do.link(PartOf, frm=it, to=arg.whole)]


package = Package("Feed", "1.0.0", uses={"Base": "^1.0"})

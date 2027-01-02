"""What are both Brains asked?   `{name}` in a path or a body is the id of that record.

READS change nothing and are asked by every person of the sample. WRITES run once, in order: each is a step a person or an agent takes, and as
many of them must be refused as must be let through. A new question is a new line here. The words are those of today; those a Brain of before
does not have stand in the lists for today alone."""
import json
from urllib.parse import quote

from answers.world import ORDERS

SAMPLE = ("keeper", "ann", "bob", "cat", "dan", "eve", "fay", "gus", "stranger")
RECORDS = ("task0", "task1", "task4", "task5", "task6", "task8", "task12", "task16", "task24", "library", "deep", "private", "company", "edited", "plain text", "ann")


def q(path, **asked):
    """A path with its question. A `{name}` stays as it is, to be filled in when it is asked; what is no text is written as JSON."""
    said = []
    for name, value in asked.items():
        text = value if isinstance(value, str) else json.dumps(value)
        said.append(name.rstrip("_") + "=" + quote(text, safe="{} ," if isinstance(value, str) and "{" in value else ""))
    return path + "?" + "&".join(said)


def is_(op, field, *value): return {"op": op, "args": [{"op": "get", "args": ["record." + field]}, *value]}


WHERE = {
    "open": {"all": [is_("eq", "state", "open")]},
    "open and high": {"all": [is_("eq", "state", "open"), is_("ge", "rank", 10)]},
    "either": {"any": [is_("lt", "rank", 3), is_("in", "state", ["late", "none"])]},
    "nested": {"all": [is_("ne", "state", "done"), {"any": [is_("gt", "rank", 15), is_("contains", "name", "amber")]}]},
    "no due": {"all": [is_("missing", "due")]},
    "due and begins": {"all": [is_("exists", "due"), is_("starts_with", "name", "b")]},
    "past": {"all": [is_("past", "due")]},
    "wrong type": {"all": [is_("eq", "rank", "1")]},
}
FIND = {
    "all tasks": dict(kind="Task", most=20),
    "every Kind of these": dict(words="amber", most=30),
    "a Kind nobody has": dict(kind="Nothing"),
    "with the ended": dict(kind="Task", most=20, ended=True),
    "in a Collection": dict(kind="Task", in_="{library}"),
    "in a private one": dict(in_="{private}", kind="Task"),
    "words": dict(kind="Task", words="amber"),
    "two words": dict(words="amber birch"),
    "words and a condition": dict(kind="Task", words="river", where=WHERE["open"]),
    "a name": dict(words="edited twice"),
    "old words": dict(words="edited once"),
    "odd names": dict(words="Ünï"),
    "too many": dict(kind="Task", most=5000),
    **{"where " + name: dict(kind="Task", where=where, most=30) for name, where in WHERE.items()},
    **{"by " + order: dict(kind="Task", order=order, most=15) for field in ORDERS for order in ("record." + field, "-record." + field)},
    "by rank, some": dict(kind="Task", order="record.rank", where=WHERE["either"], most=15),
}


def reads():
    """[(name, path)], for GET. A list is followed to its end, page after page."""
    out = [("find " + name, q("/v1/find", **asked)) for name, asked in FIND.items()]
    out += [("read " + name, "/v1/node/{%s}" % name) for name in RECORDS]
    out += [("read version 1", "/v1/node/{edited}/rev/1"), ("read a version there is not", "/v1/node/{edited}/rev/9"),
            ("read no record", "/v1/node/00000000-0000-4000-8000-0000000000ff"),
            ("read many", q("/v1/nodes", ids=",".join("{%s}" % name for name in RECORDS)))]
    for root in ("library", "folder", "private"):
        for depth in (1, 3):
            out.append(("walk %s, %d deep" % (root, depth), q("/v1/walk", node="{%s}" % root, kind="in", way="in", depth=depth, most=5)))
    out += [("walk up", q("/v1/walk", node="{task24}", kind="in", way="out", depth=5)), ("members", q("/v1/walk", node="{company}", kind="member", way="in", depth=2))]
    return out


def reads_of_today():
    """What was asked otherwise before, or answered in another form."""
    return [("who am I", "/v1/whoami"), ("Settings", "/v1/setting"), ("my Rights", "/v1/rights"), ("Rights on task0", q("/v1/node/{task0}", wants={"pieces": ["rights"]})), 
            ("only two fields", q("/v1/find", kind="Task", most=10, fields="name,rank")), ("a body not whole", q("/v1/node/{task0}", wants={"bytes": 400})),
            ("a condition that is none", q("/v1/find", kind="Task", where={"all": [{"op": "eq", "args": ["x"]}]})),
            ("tally by state", q("/v1/tally", where={"kind": "Errand"}, by="record.state")),
            ("tally by two", q("/v1/tally", where={"kind": "Errand", "where": {"all": [is_("gt", "rank", 9)]}}, by="record.state,record.rank")),
            ("tally a sum", q("/v1/tally", where={"kind": "Task"}, of="record.rank", by="record.state"))]


NOTE = {"kind": "Note", "name": "made now"}


def link(src, kind, dst, op="link"): return {"op": op, "src": "{%s}" % src, "dst": "{%s}" % dst, "kind": kind}
def edit(name, rev, body): return {"op": "edit", "id": "{%s}" % name, "rev": rev, "change": {"body": body}}
def make(name, body=NOTE, **more): return {"op": "make", "key": name, "body": body, **more}


def writes():
    """[(who, name, the body of POST /v1/batch)]"""
    batch = lambda who, name, *ops, **more: (who, name, dict({"ops": list(ops)}, **more))
    fact = lambda node, body, source="asked": {"op": "add_fact", "node": "{%s}" % node, "body": body, "source": source}
    out = [batch(None, "a record from nobody", make("late one")), batch("stranger", "a record from a stranger", make("late one")), batch("ann", "a record", make("late one")),
           batch("bob", "the same name by another", make("late one"))]
    given = (("gus", "see", "task2"), ("all", "see", "task8"), ("task4", "in", "private"))
    taken = (("team", "change", "task0"), ("ann", "change", "task8"))
    for who in SAMPLE:                                      # who may change what: the same edit by each, at a version that is never right for two
        out += [batch(who, "edit task0", edit("task0", 1, {"kind": "Task", "name": "changed by " + who, "rank": 1, "state": "open"})),
                batch(who, "edit task5 too late", edit("task5", 7, NOTE)),
                batch(who, "a Fact on task1", fact("task1", {"kind": "said", "by": who})),
                batch(who, "a Fact as the core", fact("task0", {"x": 1}, "core"))]
        out += [batch(who, "%s %s %s" % one, link(*one)) for one in (*given, (who, "member", "sales"), (who, "change", "task12"))]
        out += [batch(who, "no more: %s %s %s" % one, link(*one, op="unlink")) for one in taken]
        out += [batch(who, "end task20", {"op": "end", "id": "{task20}"})]
    three = [{**make("b1"), "as": "n"}, {"op": "link", "src": "$n", "dst": "{library}", "kind": "in"},
             {"op": "add_fact", "node": "$n", "body": {"kind": "said", "text": "hello"}, "source": "asked"}]
    number = "same-answer-000000000001"
    return out + [
        batch("ann", "a circle", link("folder", "in", "deep")), batch("ann", "a Group in its own", link("company", "member", "team")), batch("ann", "no such link", link("task8", "boss", "task0")),
        batch("cat", "her own Right away", link("cat", "change", "task2", op="unlink")), batch("ann", "an edit of before", edit("edited", 1, NOTE)),
        batch("ann", "two fields", {"op": "edit", "id": "{task8}", "rev": 1, "change": {"fields": {"state": "late"}, "without": ["due"]}}),
        batch("ann", "three in one", *three, request=number), batch("ann", "sent again", *three, request=number), batch("ann", "the number of another", make("b4"), request=number),
        batch("ann", "one refused, none done", make("b2"), link("ann", "member", "sales")), batch("ann", "only tried", make("b3"), try_only=True),
        batch("ann", "an operation there is not", {"op": "burn"}), batch("ann", "nothing in it")]


def tools():
    """[(who, name, Tool, inputs)], asked over MCP by a Brain of today; which Tools are offered is asked for each person as well."""
    each = [("find", "find", {"kind": "Task", "most": 5}), ("open", "open", {"node": "{task0}"}), ("open several", "open_many", {"nodes": ["{task0}", "{task4}", "{task5}"]}),
            ("walk", "walk", {"node": "{library}", "kind": "in", "way": "in", "depth": 3}), ("a Tool there is not", "no_such_tool", {})]
    return [(who, *one) for who in SAMPLE for one in each] + [
        ("ann", "one Errand", "add_errand", {"name": "by a Tool", "state": "open"}), ("ann", "a field more", "add_errand", {"name": "x", "state": "open", "more": 1}),
        ("ann", "a field less", "add_errand", {"name": "x"}), ("gus", "a name too long", "add_errand", {"name": "x" * 300, "state": "open"}),
        ("stranger", "an Errand", "add_errand", {"name": "x", "state": "open"})]

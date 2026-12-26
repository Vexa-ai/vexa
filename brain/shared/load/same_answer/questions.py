"""What both brains are asked. A question is (name, who asks, method, path, body); `{name}` in a path or a body is the id of that record.

READS change nothing and are asked by every person of the sample. WRITES run once, in order: each is a step a person or an agent takes, and
as many of them must be refused as must be let through. A new question is a new line here.
"""
import json
from urllib.parse import quote

SAMPLE = ("operator", "ann", "bob", "cat", "dan", "eve", "fay", "gus", "stranger")
RECORDS = ("task0", "task1", "task4", "task5", "task6", "task8", "task12", "task16", "task24", "library", "deep", "private", "company", "edited", "plain text", "ann")


def q(path, **asked):
    """A path with its query. A `{name}` stays as it is, to be filled in when it is asked; a condition is written as JSON."""
    said = []
    for key, value in asked.items():
        text = json.dumps(value) if isinstance(value, dict) else str(value)
        said.append(key.rstrip("_") + "=" + quote(text, safe="{} ," if isinstance(value, str) and "{" in value else ""))
    return path + "?" + "&".join(said)


def is_(field, op, value=None):
    leaf = {"path": "record." + field, "op": op}
    return leaf if value is None else dict(leaf, value=value)


WHERE = {
    "open": {"all": [is_("state", "eq", "open")]},
    "open and high": {"all": [is_("state", "eq", "open"), is_("rank", "ge", 10)]},
    "either": {"any": [is_("rank", "lt", 3), is_("state", "in", ["late", "none"])]},
    "nested": {"all": [is_("state", "ne", "done"), {"any": [is_("rank", "gt", 15), is_("name", "contains", "amber")]}]},
    "no due": {"all": [is_("due", "missing")]},
    "due and begins": {"all": [is_("due", "exists"), is_("name", "starts_with", "b")]},
    "past": {"all": [is_("due", "past")]},
    "wrong type": {"all": [is_("rank", "eq", "1")]},
}
FIND = {
    "all tasks": dict(kind="Task", lim=20),
    "every kind": dict(lim=30),
    "a kind nobody has": dict(kind="Nothing"),
    "short bodies": dict(kind="Task", lim=10, body_bytes=40),
    "two fields": dict(kind="Task", lim=10, fields="name,rank"),
    "with the ended": dict(kind="Task", lim=20, ended=1),
    "a small answer": dict(kind="Task", lim=50, max_bytes=2000),
    "in a collection": dict(kind="Task", in_="{library}"),
    "in a private one": dict(in_="{private}"),
    "held": dict(held_by="{team}", held="change"),
    "words": dict(kind="Task", q="amber"),
    "two words": dict(q="amber birch"),
    "words and a condition": dict(kind="Task", q="river", where=WHERE["open"]),
    "agents' tools": dict(kind="Tool", lim=100, body_bytes=60),
    "types": dict(kind="Type", lim=100, body_bytes=60),
    "too many": dict(kind="Task", lim=501),
    "an order nobody declared": dict(kind="Task", order="record.about"),
    "a condition that is none": dict(kind="Task", where={"all": [{"path": "name", "op": "eq", "value": "x"}]}),
    **{"where " + name: dict(kind="Task", where=where, lim=30) for name, where in WHERE.items()},
    **{"by %s%s" % (order, " upwards" if desc == 0 else ""): dict(kind="Task", order=order, desc=desc, lim=15)
       for order in ("record.rank", "record.due", "record.name", "record.state") for desc in (1, 0)},
    "by rank, some": dict(kind="Task", order="record.rank", where=WHERE["either"], lim=15),
}


def reads():
    """[(name, path)], for GET. The answers of a list are followed to its end, page after page."""
    out = [("who am I", "/v1/whoami"), ("health", "/v1/health"), ("settings", "/v1/setting?key=broker_identity")]
    out += [("find " + name, q("/v1/find", **asked)) for name, asked in FIND.items()]
    for name in RECORDS:
        here = "{%s}" % name
        out += [("read " + name, "/v1/node/" + here), ("read %s, its links" % name, q("/v1/node/" + here, include="links,grants")),
                ("bytes of " + name, "/v1/bytes/" + here)]
    out += [("read revision 1", "/v1/node/{edited}/rev/1"), ("read a revision there is not", "/v1/node/{edited}/rev/9"),
            ("read no record", "/v1/node/00000000-0000-4000-8000-0000000000ff"), ("read no id", "/v1/node/nothing"),
            ("read many", q("/v1/nodes", ids=",".join("{%s}" % name for name in RECORDS)))]
    for root in ("library", "folder", "private", "queue"):
        for depth in (1, 3):
            out.append(("walk %s, %d deep" % (root, depth), q("/v1/walk", node="{%s}" % root, kind="in", dir="in", depth=depth, lim=5)))
    out += [("walk up", q("/v1/walk", node="{task24}", kind="in", dir="out", depth=5)), ("walk with the ended", q("/v1/walk", node="{library}", kind="in", dir="in", depth=5, ended=1)),
            ("walk by rank", q("/v1/walk", node="{library}", kind="in", dir="in", type="Task", order="rank", lim=3)),
            ("members", q("/v1/walk", node="{company}", kind="member", dir="in", depth=2)),
            ("count in", q("/v1/count", node="{library}", kind="in", dir="in")), ("count members", q("/v1/count", node="{company}", kind="member", dir="in")),
            ("sum", q("/v1/sum", node="{library}", kind="in", dir="in", field="rank", group="{company}")),
            ("tally by state", q("/v1/tally", kind="Errand", group_by="record.state")),
            ("tally by two", q("/v1/tally", kind="Errand", group_by="record.state,record.rank", count_where={"all": [is_("rank", "gt", 9)]})),
            ("tally by a field not declared", q("/v1/tally", kind="Task", group_by="record.state")),
            ("tally by month", q("/v1/tally", kind="Task", time="record.due", bucket="month", within=8000, before=700)),
            ("tally a sum", q("/v1/tally", kind="Task", of="record.rank", agg="sum", by="record.state")),
            ("search", q("/v1/search", q="amber")), ("search a name", q("/v1/search", q="edited twice")), ("search old words", q("/v1/search", q="edited once")),
            ("search odd names", q("/v1/search", q="Ünï")), ("search nothing", q("/v1/search", q=""))]
    return out


def asks():
    """[(name, tool, arguments)], asked over MCP; the list of offered tools is asked for each person as well."""
    return [("find", "find", {"kind": "Task", "lim": 5}), ("find words", "find", {"q": "amber", "lim": 5}), ("get_node", "get_node", {"id": "{task0}"}),
            ("get_nodes", "get_nodes", {"ids": ["{task0}", "{task4}", "{task5}"]}), ("walk", "walk", {"node": "{library}", "kind": "in", "dir": "in", "depth": 3}),
            ("find, two kinds of condition", "find", {"kind": "Task", "where": WHERE["nested"], "lim": 5}), ("whoami", "whoami", {}), ("a tool there is not", "no_such_tool", {})]


def writes():
    """[(who, name, method, path, body)]. `new:<name>` as a key keeps the id the answer gives under that name."""
    edit = lambda who, name, rev, body: (who, "edit %s at %d" % (name, rev), "PUT", "/v1/node/{%s}" % name, {"rev": rev, "body": body})
    link = lambda who, src, kind, dst, **more: (who, "%s %s %s" % (src, kind, dst), "POST", "/v1/link", dict({"src": "{%s}" % src, "dst": "{%s}" % dst, "kind": kind}, **more))
    end = lambda who, src, kind, dst: (who, "no more: %s %s %s" % (src, kind, dst), "DELETE", "/v1/link", {"src": "{%s}" % src, "dst": "{%s}" % dst, "kind": kind})
    batch = lambda who, name, *ops, **more: (who, name, "POST", "/v1/batch", dict({"ops": list(ops)}, **more))
    note = {"kind": "Note", "name": "made now"}
    out = [(None, "a record from nobody", "POST", "/v1/node", {"body": note}), ("stranger", "a record from a stranger", "POST", "/v1/node", {"body": note}),
           ("ann", "a record", "POST", "/v1/node", {"key": "late one", "body": note}), ("ann", "the same key again", "POST", "/v1/node", {"key": "late one", "body": note}),
           ("bob", "the same key by another", "POST", "/v1/node", {"key": "late one", "body": note}),
           ("ann", "an id of one's own choice", "POST", "/v1/node", {"id": "0aa00000-0000-4000-8000-0000000009ff", "body": note})]
    for who in SAMPLE:                                      # who may change what: the same edit by each, at a revision that is never right for two
        out += [edit(who, "task0", 1, {"kind": "Task", "name": "changed by " + who, "rank": 1, "state": "open"}), edit(who, "task5", 7, note),
                (who, "a fact on task1", "POST", "/v1/fact", {"node": "{task1}", "body": {"kind": "said", "by": who}, "source": "asked"}),
                (who, "a fact as the core", "POST", "/v1/fact", {"node": "{task0}", "body": {"x": 1}, "source": "core"}),
                link(who, "gus", "see", "task2"), link(who, who, "member", "sales"), link(who, who, "change", "task12"), link(who, "all", "see", "task8"),
                link(who, "task4", "in", "private"), end(who, "team", "change", "task0"), end(who, "ann", "change", "task8"),
                batch(who, "end task20", {"op": "end", "id": "{task20}", "reason": "tried"}), batch(who, "an install by hand", {"op": "install"}, {"op": "node", "body": note}),
                (who, "a setting", "POST", "/v1/setting", {"key": "worker_on", "value": False})]
    out += [link("ann", "folder", "in", "deep"), link("ann", "company", "member", "team"), link("ann", "task8", "boss", "task0"), link("ann", "ann", "see", "ann"),
            end("cat", "cat", "change", "task2"), edit("ann", "edited", 1, note), edit("ann", "edited", 2, "only text now"),
            ("ann", "a patch", "PUT", "/v1/node/{task8}", {"rev": 1, "patch": [{"path": ["state"], "set": "late"}, {"path": ["due"], "unset": True}]}),
            ("ann", "a patch that does not fit", "PUT", "/v1/node/{task8}", {"rev": 2, "patch": [{"path": ["name"], "is": "no"}, {"path": ["name"], "set": "x"}]}),
            batch("ann", "three in one", {"op": "node", "key": "b1", "as": "n", "body": note}, {"op": "link", "src": "n", "dst": "{library}", "kind": "in"},
                  {"op": "fact", "node": "n", "body": {"kind": "said", "text": "hello"}, "source": "asked"}, request_id="same-answer-000000000001"),
            batch("ann", "sent again", {"op": "node", "key": "b1", "as": "n", "body": note}, {"op": "link", "src": "n", "dst": "{library}", "kind": "in"},
                  {"op": "fact", "node": "n", "body": {"kind": "said", "text": "hello"}, "source": "asked"}, request_id="same-answer-000000000001"),
            batch("ann", "the id of another batch", {"op": "node", "body": note}, request_id="same-answer-000000000001"),
            batch("ann", "one refused, none done", {"op": "node", "key": "b2", "body": note}, {"op": "link", "src": "{ann}", "dst": "{sales}", "kind": "member"}),
            batch("ann", "only tried", {"op": "node", "key": "b3", "body": note}, dry_run=True), ("ann", "what was only tried", "GET", "/v1/node/" + "{ann's b3}", None),
            batch("ann", "an op there is not", {"op": "burn"}), batch("ann", "nothing in it"), ("ann", "not what a batch is", "POST", "/v1/batch", {"ops": "x"}),
            ("ann", "erase with a token alone", "POST", "/v1/erase", {"who": "{ann}"}),
            ("ann", "claim", "POST", "/v1/claim", {"queue": "{queue}", "seconds": 60}), ("bob", "claim another's", "POST", "/v1/claim", {"queue": "{queue}", "seconds": 60}),
            ("ann", "done with no lease", "POST", "/v1/done", {"item": "{work2}", "lease": 1, "result": {"ok": True}})]
    return out


TOOLS = [("ann", "add_company", {"name": "Acme", "domain": "acme.example", "about": ""}, "acme"), ("ann", "add_person", {"name": "Bo", "email": "", "title": "Buyer", "about": ""}, "bo"),
         ("ann", "add_deal", {"name": "Pilot", "company": "{acme}", "amount": "10", "currency": "EUR", "next_step": ""}, "pilot"),
         ("cat", "add_deal", {"name": "Not hers", "company": "{acme}", "amount": "", "currency": "", "next_step": ""}, None),
         ("ann", "add_company", {"name": "No domain"}, None), ("ann", "add_company", {"name": "X", "domain": "", "about": "", "more": 1}, None),
         ("ann", "win_pipeline", {"record": "{pilot}", "rev": 1}, None), ("ann", "lose_pipeline", {"record": "{pilot}", "rev": 2}, None),
         ("bob", "win_pipeline", {"record": "{pilot}", "rev": 2}, None), ("ann", "add_errand", {"name": "by a tool", "state": "open"}, "errand"),
         ("gus", "add_errand", {"name": "x" * 300, "state": "open"}, None), ("stranger", "add_errand", {"name": "x", "state": "open"}, None)]

"""Which requests are asked while many people are there?   Every kind of reading, and every place that was slow once: such a place is a line here
for good.

A kind is (name, how many of a hundred, the request). The request gets a source of chance, one person and the size, and gives who asks, the
method, the path, the body, and which status is the right one."""
import json
import urllib.parse

from measured import made

BOUND = 300         # milliseconds, for 95 of 100. A release that is faster lowers it


def path(door, **asked):
    """An argument is a text as it is, or JSON, as core/api/server/at_v1.py reads them."""
    return door + "?" + urllib.parse.urlencode({name.rstrip("_"): value if isinstance(value, str) else json.dumps(value) for name, value in asked.items()})


def field(op, name, *value): return {"all": [{"op": op, "args": [{"op": "get", "args": ["record." + name]}, *value]}]}


def get(who, where, status=200): return who, "GET", where, None, status


def a_record(r, n, size):
    own, shared = made.own(n, r.randrange(size["records"])), made.shared(n // made.GROUP, r.randrange(size["group_records"]))
    return get(made.person(n), "/v1/node/" + r.choice((own, shared)))


def of_another(r, n, size):
    """The answer is no, and no is quick too."""
    other = (n + made.GROUP) % size["people"]
    return get(made.person(n), "/v1/node/" + made.own(other, r.randrange(1, size["records"])), status=404)


def fifty(r, n, size):
    """As many as the database reads in one question."""
    ids = [made.own(n, k) for k in range(25)] + [made.shared(n // made.GROUP, k) for k in range(25)]
    return get(made.person(n), path("/v1/nodes", ids=",".join(ids), wants={"facts": {"most": 10}, "links": {"most": 10}}))


def newest(r, n, size): return get(made.person(n), path("/v1/find", kind="Parcel", most=50))
def sees_one(r, n, size): return get(made.SEES_ONE, path("/v1/find", kind="Parcel", most=50))
def words(r, n, size): return get(made.person(n), path("/v1/find", words=r.choice(made.WORDS)))
def nobody_meets(r, n, size): return get(made.person(n), path("/v1/find", kind="Parcel", where=field("eq", "rank", -1)))
def no_such_fact(r, n, size): return get(made.person(n), path("/v1/find", kind="Parcel", where=field("exists", "facts.never.text")))
def shelf(r, n, size): return get(made.person(n), path("/v1/walk", node=made.shelf(n // made.GROUP), kind="in", way="in", most=50))
def how_many(r, n, size): return get(made.person(n), path("/v1/tally", where={"kind": "Parcel", "within": made.shelf(n // made.GROUP)}))


def linked_from_everywhere(r, n, size):
    return get(made.person(n), path("/v1/node/" + made.shelf(n // made.GROUP), wants={"pieces": ["body", "links", "rights"], "links": {"most": 100}}))


def long_history(r, n, size): return get(made.person(1), path("/v1/node/" + made.OLD_RECORD, wants={"facts": {"most": 100}}))


def tools(r, n, size):
    return made.person(n), "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, 200


READS = [
    ("open a record", 40, a_record),
    ("the newest of a large Kind", 12, newest),
    ("what lies on a shelf", 12, shelf),
    ("search by a word", 8, words),
    ("50 records at once", 5, fifty),
    ("the Tools a person is offered", 5, tools),
    ("a record linked from everywhere", 4, linked_from_everywhere),
    ("how many lie on a shelf", 3, how_many),
    ("a record one may not see", 3, of_another),
    ("a record with a long history", 2, long_history),
    ("a list of which one sees one", 2, sees_one),
    ("a condition nobody meets", 2, nobody_meets),
    ("a Fact no record has", 2, no_such_fact),
]

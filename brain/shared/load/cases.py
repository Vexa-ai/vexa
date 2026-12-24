"""The slow places that are known, each as one thing to do again and again. A place that was slow once is a line here for good.

A case is (name, what is asked, the bound in milliseconds for the 95th in a hundred, how often). It gets the brain and the size and
answers with a function of n that does it once and says the status. What it needs is prepared before the clock starts.
"""
import json
import time
import urllib.parse

import psycopg

import made
from brains import api_module

READ, WRITE = 300, 500


def path(door, **asked):
    return door + "?" + urllib.parse.urlencode({k.rstrip("_"): json.dumps(v) if isinstance(v, dict) else v for k, v in asked.items()})


def where(field, op, value=None):
    leaf = {"path": "record." + field, "op": op}
    return {"all": [leaf if value is None else dict(leaf, value=value)]}


def get(brain, who, *paths):
    token = brain.token(who)
    return lambda n: brain.ask("GET", paths[n % len(paths)], token=token)[0]


def send(brain, who, method, door, body):
    """`body(n)` is what the n-th request carries."""
    token = brain.token(who)
    return lambda n: brain.ask(method, door, body(n), token)[0]


def record(brain, size):
    return get(brain, made.person(1), *["/v1/node/" + made.own(1, k) for k in range(size["records"])])


def refused(brain, size):
    """Somebody else's record: the answer is no, and no is quick too."""
    ask = get(brain, made.person(1), *["/v1/node/" + made.own(25, k) for k in range(size["records"])])
    return lambda n: 200 if ask(n) in (403, 404) else 500


def many_records(brain, size):
    """As many as one request may name."""
    ids = [made.own(1, k) for k in range(25)] + [made.shared(0, k) for k in range(25)]
    return get(brain, made.person(1), path("/v1/nodes", ids=",".join(ids), facts_limit=10, links_limit=10))


def newest(brain, size):
    return get(brain, made.person(1), path("/v1/find", kind="Parcel", lim=50))


def sees_few(brain, size):
    """A list for somebody who may see one record of the kind among all of them: a new person with one share."""
    who = made.made_id("person", "few")
    brain.ask("POST", "/v1/node", {"id": who, "body": {"kind": "Person", "name": "Few"}}, brain.token(who))
    brain.ask("POST", "/v1/link", {"src": who, "dst": made.own(1, 0), "kind": "see"}, brain.token(made.person(1)))
    return get(brain, who, path("/v1/find", kind="Parcel", lim=50))


def condition_nobody_meets(brain, size):
    return get(brain, made.person(1), path("/v1/find", kind="Parcel", where=where("rank", "eq", -1)))


def fact_nobody_has(brain, size):
    return get(brain, made.person(1), path("/v1/find", kind="Parcel", where=where("facts.never.text", "exists")))


def words(brain, size):
    return get(brain, made.person(1), *[path("/v1/search", q=word) for word in made.WORDS[:20]])


def linked_from_everywhere(brain, size):
    return get(brain, made.person(0), path("/v1/node/" + made.shelf(0), links_limit=100, include="links,grants"))


def walk(brain, size):
    return get(brain, made.person(1), path("/v1/walk", node=made.shelf(0), kind="in", dir="in", depth=3, lim=100))


def tools_offered(brain, size):
    return send(brain, made.person(1), "POST", "/mcp", lambda n: {"jsonrpc": "2.0", "id": n, "method": "tools/list", "params": {}})


def tools_first(brain, size):
    """Another person each time, so that nothing about them is known yet."""
    tokens = [brain.token(made.person(n)) for n in range(2, 34)]
    return lambda n: brain.ask("POST", "/mcp", {"jsonrpc": "2.0", "id": n, "method": "tools/list", "params": {}}, tokens[n])[0]


def own_test_people(brain, size):
    """Sign-in finds the test people a person made, with the API's own two statements, as that person. They must read by record: by the
    kind of fact alone they read every fact there is."""
    claims, signin = (api_module(brain.api, "signin." + one, "signin.py") for one in ("owned_people", "accounts_for_tests"))
    who, asked = made.person(1), {"me": made.person(1), "src": signin.TEST_SOURCE, "ids": [made.person(n) for n in range(10)]}
    c = psycopg.connect(brain.dsn("core_app"))

    def ask(n):
        c.execute("SELECT set_config('core.caller', %s, true)", (who,))
        for statement in (claims.CLAIMS_OF, signin.MADE_OF):
            c.execute(statement, asked).fetchall()
        c.rollback()
        return 200
    return ask


def one_record_made(brain, size):
    return send(brain, made.person(1), "POST", "/v1/node", lambda n: {"key": "case %d %s" % (n, time.time_ns()), "body": {"kind": "Parcel", "name": "made", "rank": n}})


def long_text(brain, who, name):
    """A record of 8,000 words -> its id"""
    body = {"kind": "Parcel", "name": name, "about": " ".join(made.WORDS[k * 7 % len(made.WORDS)] + str(k % 1000) for k in range(8000))}
    return brain.ask("POST", "/v1/node", {"key": "long " + name, "body": body}, brain.token(who))[1]["id"]


def one_word_changed(brain, size):
    who = made.person(1)
    node, token, rev = long_text(brain, who, "edited"), brain.token(who), [0]
    rev[0] = brain.ask("GET", "/v1/node/" + node, token=token)[1]["rev"]

    def once(n):
        status, answer = brain.ask("PUT", "/v1/node/" + node, {"rev": rev[0], "set": {"name": "edited %d" % n}}, token)
        rev[0] = answer.get("rev", rev[0])
        return status
    return once


def long_text_shared(brain, size):
    who = made.person(1)
    node = long_text(brain, who, "shared")
    return send(brain, who, "POST", "/v1/link", lambda n: {"src": made.person(30 + n), "dst": node, "kind": "see"})


CASES = [
    ("open a record", record, READ, 200),
    ("a record one may not see", refused, READ, 200),
    ("50 records at once", many_records, READ, 50),
    ("the newest of a large kind", newest, READ, 100),
    ("a list of which one may see one record", sees_few, READ, 30),
    ("a condition no record meets", condition_nobody_meets, READ, 30),
    ("a fact no record has", fact_nobody_has, READ, 30),
    ("search by a word", words, READ, 60),
    ("a record linked from everywhere", linked_from_everywhere, READ, 50),
    ("walk a collection", walk, READ, 50),
    ("the tools a person is offered", tools_offered, READ, 50),
    ("the tools, asked by somebody new", tools_first, READ, 30),
    ("a person's own test people, at sign-in", own_test_people, READ, 30),
    ("make a record", one_record_made, WRITE, 100),
    ("change one field of a long text", one_word_changed, WRITE, 30),
    ("share a long text", long_text_shared, WRITE, 30),
]


def large_group(brain, members=20000):
    """One statement that adds this many members to a group, by the person all of them belong to, with the Core's own limits on. -> ms"""
    who, group = made.person(2), made.made_id("group", "large")
    w = made.Writer(brain.dsn("owner"))
    w.ROWS = 1000                       # nobody else writes meanwhile
    w.as_(who)
    w.nodes([(group, '{"kind": "Group", "name": "Large"}')] + [(made.made_id("member", n), '{"kind": "Contact"}') for n in range(members)])
    w.c.commit()
    w.c.close()
    with psycopg.connect(brain.dsn("core_app")) as c:
        c.execute("SELECT set_config('core.caller', %s, true)", (who,))
        begun = time.perf_counter()
        c.execute("INSERT INTO link (src, dst, kind) SELECT unnest(%s::uuid[]), %s, 1", ([made.made_id("member", n) for n in range(members)], group))
        return (time.perf_counter() - begun) * 1000

"""What is put in force at a place holds there and below, at any depth (sql/packages/places.sql): an operator, a partner, its customer, the customer's
department, and a neighbour of the customer. No step of it knows how many levels there are.
  1 one release, put in force by one call, reaches everyone below; the same text goes in at any other place
  2 a package below uses one from above, and a name taken above is not taken again
  3 what people write stays at their place: neither the neighbour nor the place above reads it
  4 only the person who made a place puts anything in force there, and a release gives away nothing that is not its own
  5 a page is shown at a place by one link, with no release
  6 what the topmost place puts in force later under a name used below: the kind below still holds, for a new record too, and of two tools the operator's is offered
  7 the same holds ten places down"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_written import *

from core.api.records import find, limits, releases
from core.api.tools import declared_tools
sys.path.insert(0, os.path.join(REPO, "shared", "stand"))
from fixtures.limits import limits_text

ALL_CHANGES = ["new", "changed", "gone", "gains", "loses"]


def package(name="Loop", kind="Signal", ver="1.0.0", more=(), uses=None, field="line", without=()):
    """a release: its setup, a kind, a collection that every place keeps for itself, a tool, and what the brain keeps of the release. Everyone it speaks of is
    everyone at the place it is put in force at"""
    low = name.lower(); st = "setup:%s/%s" % (low, ver); rel = "%s@%s" % (name, ver); n = [int(x) for x in ver.split(".")]
    inside = [{"kind": "in", "dst_key": st}]; seen = [{"kind": "see", "holder": ALL}]
    recs = [
        {"key": st, "body": {"kind": "Setup", "shape": "Setup/1", "name": name, "version": n[0] * 10000 + n[1] * 100 + n[2]}, "links": [], "grants": seen},
        {"key": "kind:%s/%s" % (low, kind.lower()), "body": {"kind": "Kind", "name": kind, "shape": "Kind/2", "mode": "refuse", "fields": {field: {"required": True}}}, "links": inside, "grants": seen},
        {"key": "collection:%s/inbox" % low, "body": {"kind": "Collection", "name": "Inbox", "each": True}, "links": inside, "grants": seen},
        {"key": "tool:%s/new" % low, "body": {"kind": "Tool", "name": "new_" + kind.lower(), "description": "One more", "input": {"type": "object", "properties": {}}, "steps": []}, "links": inside, "grants": seen},
        {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": name, "version": ver, "digest": rel, "types": [kind], "names": {"Kind": [kind], "tool": ["new_" + kind.lower()]},
                                           "members": [], "public": [], "contributions": [], "uses": uses or {}}, "links": [], "grants": seen},
        {"key": "installed:" + low, "body": {"kind": "Installed", "package": name, "version": ver, "release": rel, "digest": rel}, "links": [], "grants": seen}]
    return {"package": name, "scope": "all", "version": ver, "uses": uses or {}, "records": [r for r in recs if r["key"].split(":")[0] not in without] + list(more)}


def main():
    B = Brain("core_any_depth"); w = B.w; partner, customer, person = B.people
    neighbour, below = w.person(9971, J({"kind": "Person", "name": "neighbour"})), w.person(9972, J({"kind": "Person", "name": "below"}))
    group = lambda who, name: B.node(who, "place:" + name, {"kind": "Group", "name": name})
    P, K, D, N = group(partner, "partner"), group(customer, "customer"), group(customer, "department"), group(neighbour, "neighbour")

    w.link(customer, D, K, MEMBER)
    for low, who in ((K, customer), (N, neighbour)):                 # the partner lets them change its group for as long as it takes to join
        w.link(partner, who, P, 3); w.link(who, low, P, MEMBER); w.run(partner, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3 RETURNING 1", (who, P))
    w.link(customer, customer, K, MEMBER); w.link(partner, partner, P, MEMBER); w.link(neighbour, neighbour, N, MEMBER)
    w.join(customer, person, D); w.join(customer, below, D)

    def ask(me, at, *releases, **how):
        how = how or {"only_try": True}
        try: return w.run(me, "SELECT core_apply(%s::json, looked_at => %s, only_try => %s, only_these => %s, at => %s)", (J(list(releases)), how.get("looked_at"), how.get("only_try", False), how.get("only"), at))[0][0]
        except psycopg.Error as e: return (e.sqlstate, e.diag.constraint_name, e.diag.message_primary, e.diag.context)
    well = lambda a: isinstance(a, dict) and not a["in_the_way"]
    tools = lambda who: sorted(json.loads(r[0])["name"] for r in w.run(who, "SELECT body FROM core_landed_tools()"))
    sees = lambda who, n: w.run(who, "SELECT core_may_see(%s)", (n,))[0][0]
    def file(who, n, box):
        try: B.write(who, [{"op": "link", "src": n, "dst": box, "kind": "in"}]); return True
        except errors.Fail as e: return e.msg
    def put(who, at, r):
        try: return releases.apply(who, {"releases": [r], "at": at, "only": ALL_CHANGES})
        except errors.Fail as e: return (e.status, e.msg)
    at_key = lambda place, key: str(w.one("SELECT core_apply_id(core_keeper(%s), NULL, %s)", (place, key)))

    lim = json.loads(limits_text()); B.node(B.op, "operator:limits", lim); B.write(B.op, [{"op": "link", "src": ALL, "dst": B.id("operator:limits"), "kind": "see"}]); limits.read()

    # ---- 1
    was = B.last(); look = ask(partner, P, package()); C.add("1 the partner looks, and nothing is written", well(look) and B.last() == was, look)
    if not well(look): return finish("any-depth", C, "the first look was refused")
    done = ask(partner, P, package(), looked_at=look["digest"]); C.add("1 what was looked at goes in", well(done), done)
    was = B.last(); again = ask(partner, P, package(), only=["new"]); C.add("1 sent again it changes nothing", well(again) and not again["changes"], again)
    C.add("1 its tool reaches the partner, the customer, the department and the neighbour", all(tools(x) == ["new_signal"] for x in (partner, customer, person, neighbour)), [tools(x) for x in (partner, customer, person, neighbour)])
    C.add("1 and nobody outside", tools(B.op) == [], tools(B.op))
    C.add("1 the API takes the same call, and names the place", isinstance(api := put(neighbour, N, package("ByApi", "ByApi")), dict) and "new_byapi" in tools(neighbour) and "new_byapi" not in tools(person), api)
    C.add("1 who asked is kept", w.one("SELECT f.body->>'asked_by' FROM fact f WHERE f.node = %s AND f.body->>'kind' = 'put_in_force' LIMIT 1", (at_key(P, "installed:loop"),)) == str(partner))
    inbox = at_key(P, "collection:loop/inbox")

    # ---- 3
    good = B.node(person, "good", {"kind": "Signal", "line": "the department's own"}); bad = B.node(person, "bad", {"kind": "Signal"})
    C.add("3 a person of the department files with the partner's package", file(person, good, inbox) is True, file(person, good, inbox))
    C.add("1 its kind holds two places down: a record that does not fit is refused", "shape not met" in str(file(person, bad, inbox)), file(person, bad, inbox))
    C.add("3 a colleague of the department reads it", sees(below, good))
    C.add("3 the neighbour does not, nor the partner, nor the customer above", not sees(neighbour, good) and not sees(partner, good) and not sees(customer, good), [sees(x, good) for x in (neighbour, partner, customer)])
    other = B.node(neighbour, "other", {"kind": "Signal", "line": "the neighbour's own"}); C.add("3 the neighbour files beside it", file(neighbour, other, inbox) is True, file(neighbour, other, inbox))
    box = lambda who: w.run(who, "SELECT core_box_read(%s)::text", (inbox,))[0][0]
    C.add("3 each reads its own box under one name", box(person) == box(below) and box(person) != box(neighbour) and box(person) != inbox and not sees(person, other), (box(person), box(neighbour)))
    found = lambda who: [x["id"] for x in find.find(who, {"kind": ["Signal"], "in": [inbox]})["results"]]
    C.add("3 a search in it finds the caller's own", found(person) == [good] and found(neighbour) == [other] and found(partner) == [], (found(person), found(neighbour), found(partner)))
    C.add("3 nothing lies in the collection itself", w.one("SELECT count(*) FROM closure WHERE anc = %s AND kind = 5", (inbox,)) == 0)

    # ---- 2
    memo = {"key": "memo:extra/m", "body": {"kind": "Memo", "of": "@seed:kind:loop/signal"}, "links": [], "grants": []}
    extra = package("Extra", "Extra", more=[memo], uses={"Loop": "^1.0"})
    a = ask(customer, D, extra, only=ALL_CHANGES); C.add("2 a package of the department uses the partner's", well(a), a)
    C.add("2 the name leads to the partner's record", json.loads(w.one("SELECT body FROM node WHERE id = %s", (at_key(D, "memo:extra/m"),)))["of"] == at_key(P, "kind:loop/signal") if well(a) else False)
    C.add("2 it holds in the department and nowhere else", tools(person) == ["new_extra", "new_signal"] and tools(customer) == ["new_signal"] and "new_extra" not in tools(neighbour), (tools(person), tools(customer)))
    a = ask(customer, D, package("Mine", "Signal")); C.add("2 a name taken above is not taken again", isinstance(a, dict) and any(x["what"] == "taken" for x in a["in_the_way"]), a)
    a = ask(neighbour, N, package("Extra", "Extra"), only=ALL_CHANGES); C.add("1 the neighbour puts in force a package of the same name, and meets nobody", well(a), a)
    a = ask(neighbour, N, dict(package("Lone", "Lone", uses={"Extra": "^2"}))); C.add("2 a version that is not there is said", isinstance(a, dict) and any(x["what"] == "needs" for x in a["in_the_way"]), a)
    a = ask(partner, P, dict(package(), records=[])); C.add("2 what is used below is ended above all the same, and how many use it is said", well(a) and a.get("used_below") == [{"package": "Loop", "packages": 1}], a)

    # ---- 4
    w.link(customer, below, D, 3)
    for says, who, at in (("a member of the department, there", person, D), ("one who may change the department but did not make it", below, D), ("the customer, at the partner", customer, P), ("the partner, at a customer it does not run", partner, K), ("the partner, for everyone", partner, ALL)):
        was = B.last(); a = ask(who, at, package("Else", "Else")); C.add("4 refused: " + says, a[0] == "42501" and B.last() == was, a)
    secret = B.node(neighbour, "secret", {"kind": "Memo"})
    one = lambda **k: dict({"key": "memo:else/x", "body": {"kind": "Memo"}, "links": [], "grants": []}, **k)
    for says, r in (("a link to a record nobody showed them", one(links=[{"kind": "same-as", "dst": secret}])), ("a record filed in somebody else's", one(links=[{"kind": "in", "dst": box(neighbour)}])),
                    ("a member of the operators' group", {"key": "group:else", "body": {"kind": "Group", "name": "x"}, "links": [{"kind": "member", "dst": w.one("SELECT core_operator_group()::text") or P}], "grants": []})):
        was = B.last(); a = ask(customer, D, package("Else", "Else", more=[r]), only=ALL_CHANGES); C.add("4 refused by the ordinary laws: " + says, isinstance(a, tuple) and B.last() == was, a if isinstance(a, dict) else a[:3])
    a = ask(customer, D, package("Else", "Else", more=[{"key": "d:else", "body": {"kind": "GlobalDeclaration", "key": "web.shell", "value": {}}, "links": [{"kind": "in", "dst_key": "setup:else/1.0.0"}], "grants": []}]))
    C.add("4 a declaration for the whole brain is said to be one", isinstance(a, dict) and any(x["what"] == "declared" for x in a["in_the_way"]), a)
    tool = at_key(P, "tool:loop/new"); r = w.run(person, "SELECT core_may_change(%s)", (tool,))[0][0]; C.add("4 no member of the place changes what is in force there", r is False)

    # ---- 5
    page = B.node(person, "page", {"kind": "Page", "name": "Our week", "html": "<h1>Our week</h1>"}); before = [sees(x, page) for x in (below, customer, neighbour)]
    w.link(person, K, page, 2); C.add("5 a page is shown at the customer, and so in its department, and nowhere else", before == [False] * 3 and [sees(x, page) for x in (below, customer, neighbour)] == [True, True, False], [sees(x, page) for x in (below, customer, neighbour)])

    # ---- 6
    a = ask(B.op, ALL, package("Common", "Signal", field="other"), only=ALL_CHANGES); C.add("6 the operator uses the same name for everyone, and is told of nobody below", well(a), a)
    more = B.node(person, "more", {"kind": "Memo"}); file(person, more, inbox)
    r = w.act(person, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Signal", "line": "still fits here"}), good)); C.add("6 below, the nearer kind still holds", r == "done", r)
    new = lambda who, key, body, *at: B.write(who, [{"op": "node", "key": key, "body": body, "as": "x"}] + [{"op": "link", "src": "$x", "dst": d, "kind": "in"} for d in at])
    def made(*a):
        try: new(*a); return True
        except errors.Fail as e: return e.msg
    r = made(person, "new-below", {"kind": "Signal", "line": "made after"}, inbox); C.add("6 below, a new record of the nearer kind is made with its filing", r is True, r)
    r = made(person, "new-bad", {"kind": "Signal", "other": "fits everyone's"}, inbox); C.add("6 and one that fits only everyone's kind is refused there", "shape not met" in str(r), r)
    top = at_key(ALL, "tool:common/new"); given = declared_tools.declared(person)
    C.add("6 of two tools of one name the operator's is offered, so nobody below can stand in for it", given["new_signal"][0]["id"] == top and "new_extra" in given, given.get("new_signal", [{}])[0].get("id"))

    # ---- 7
    line = [D]                                                       # eight groups more, one inside the other
    for n in range(8):
        line.append(group(customer, "level %d" % n)); w.link(customer, line[-1], line[-2], MEMBER)
    last = w.person(9973, J({"kind": "Person", "name": "last"})); w.join(customer, last, line[-1])
    a = ask(customer, line[4], package("Deep", "Deep"), only=ALL_CHANGES); C.add("7 a package goes in halfway down", well(a), a)
    C.add("7 ten places below the partner its tool is there, the department's and the one of halfway", {"new_signal", "new_extra", "new_deep"} <= set(tools(last)), tools(last))
    C.add("7 above halfway that one is not", "new_deep" not in tools(person), tools(person))
    good10, bad10 = B.node(last, "good10", {"kind": "Signal", "line": "ten down"}), B.node(last, "bad10", {"kind": "Signal"})
    C.add("7 the partner's kind holds there", file(last, good10, inbox) is True and "shape not met" in str(file(last, bad10, inbox)))
    C.add("7 and what is written there stays there", not any(sees(x, good10) for x in (partner, customer, person, neighbour)))
    finish("any-depth", C, "one way to put something in force, at any depth")


if __name__ == "__main__": main()

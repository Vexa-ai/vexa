"""What an install at one place does to another, and what becomes of a place that is moved or ended (sql/packages/places.sql).
  1 whoever looks at a release at a group of their own holds up nobody's elsewhere, at the top neither; at the same place the second is told at once
  2 a neighbour sees, runs, is offered and is refused the same before and after an install beside them, whatever it holds
  3 a right that a release gives stays inside its own place: never on a record from above or beside, and never to somebody it does not know there
  4 a place that leaves another: what held from above holds no more, what it put in force itself goes on, and nothing that was written is lost
  5 a place that is ended: nothing is put in force there any more, by nobody, and its people keep what they wrote
  6 a person erases themselves: what they wrote alone in a group of their own goes, the same with a release in force there and without
  7 the keeper of a place is nobody who can act on it: the last person who may change a group stays, and a group whose maker is gone goes to another
  8 a person in several places that each keep their own of a collection says which; without that the answer names them
  9 what is filed in a collection that a place above shares fits the kind of that place too; a new record is met with the kind that holds where it is filed
  10 a package is ended whoever uses it in a place below
  11 what a person may do across places: file with a colleague, with a stranger, from outside; and whom one can leave a record to
  12 a place and a box go with any node they name, and no such node is removed while a row that names it is written"""
import os, sys, uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from any_depth import ALL_CHANGES, limits_text, package
from lc import erase
from release_checks import package as whole
from release_written import *

from core.api.records import batch, find, limits


def main():
    B = Brain("core_places_apart"); w = B.w; owner, maker, other = B.people
    worker = w.person(9971, J({"kind": "Person", "name": "worker"}))
    group = lambda who, name: B.node(who, "place:" + name, {"kind": "Group", "name": name})
    P, K, N = group(owner, "above"), group(maker, "here"), group(other, "beside")
    for low, who in ((K, maker), (N, other)):
        w.link(owner, who, P, 3); w.link(who, low, P, MEMBER); w.run(owner, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3 RETURNING 1", (who, P))
    for who, g in ((owner, P), (maker, K), (other, N)): w.link(who, who, g, MEMBER)
    w.join(maker, worker, K)

    def ask(me, at, *releases, c=None, **how):
        how = how or {"only": ALL_CHANGES}
        try: return w.run(me, "SELECT core_apply(%s::json, looked_at => %s, only_try => %s, only_these => %s, at => %s)", (J(list(releases)), how.get("looked_at"), how.get("only_try", False), how.get("only"), at), c=c)[0][0]
        except psycopg.Error as e: return (e.sqlstate, e.diag.constraint_name, e.diag.message_primary)
    well = lambda a: isinstance(a, dict) and not a["in_the_way"]
    tools = lambda who: sorted(json.loads(r[0])["name"] for r in w.run(who, "SELECT body FROM core_landed_tools()"))
    sees = lambda who, n: w.run(who, "SELECT core_may_see(%s)", (n,))[0][0]
    at_key = lambda place, key: str(w.one("SELECT core_apply_id(core_keeper(%s), NULL, %s)", (place, key)))
    def file(who, n, box):
        try: B.write(who, [{"op": "link", "src": n, "dst": box, "kind": "in"}]); return True
        except errors.Fail as e: return e.msg
    a = ask(owner, P, package()); C.add("0 the place above has a package", well(a), a)
    inbox = at_key(P, "collection:loop/inbox")

    # ---- 1
    refusal = lambda a: a[1] if isinstance(a, tuple) else None
    with psycopg.connect(dsn("core_places_apart", "core_app", APP_PW)) as one, psycopg.connect(dsn("core_places_apart", "core_app", APP_PW), autocommit=True) as two:
        two.execute("SET lock_timeout = '1s'"); one.execute("SELECT set_config('core.caller', %s, true)", (maker,))
        one.execute("SELECT core_apply(%s::json, only_these => %s, at => %s)", (J([package("Slow", "Slow")]), ALL_CHANGES, K))      # written, and its transaction stays open
        a = ask(maker, K, package("Slow", "Slow"), c=two); C.add("1 at the same place the second is told so at once", refusal(a) == "apply_another_runs", a)
        for says, who, at, name in (("beside it", other, N, "Beside"), ("above it", owner, P, "Above"), ("at the top", B.op, ALL, "Top")):
            a = ask(who, at, package(name, name), c=two); C.add("1 a call %s is not refused for it" % says, refusal(a) != "apply_another_runs", a)
            print("1 while a write at another place is open, a call %s: %s" % (says, a[2] if isinstance(a, tuple) else "went in"))
        one.rollback()

    # ---- 2
    mine = B.node(other, "mine", {"kind": "Signal", "line": "beside"}); file(other, mine, inbox); memo = B.node(other, "memo", {"kind": "Memo", "any": "thing"})
    def around():
        with w.su.transaction():
            facts = w.one("SELECT count(*) FROM fact WHERE node = ANY (%s::uuid[])", ([mine, memo, N, other],))
        return {"offered": tools(other), "sees": [sees(other, x) for x in (mine, memo, K, inbox)], "kinds": w.run(other, "SELECT count(*) FROM node")[0][0],
                "records": w.rows("SELECT id, rev FROM node WHERE id = ANY (%s::uuid[]) ORDER BY id", ([mine, memo, N, other],)), "facts": facts,
                "edits": w.act(other, "UPDATE node SET body = body WHERE id = %s AND false", (memo,))}
    was = around()
    strict = package("Grab", "Memo", field="must")                   # the kind of the neighbour's memo, with a field it lacks
    a = ask(maker, K, strict); C.add("2 a kind the neighbour uses too is put in force here", well(a), a)
    C.add("2 the look counts none of the neighbour's records", isinstance(a, dict) and not any(f["records"] for f in a["fit"] if f["kind"] == "Memo"), a.get("fit") if isinstance(a, dict) else a)
    C.add("2 the neighbour is offered, sees and has what they had", around() == was, (was, around()))
    C.add("2 and writes that kind as before", w.act(other, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Memo", "any": "other"}), memo)) == "done")
    try: here = B.node(worker, "wmemo", {"kind": "Memo"}); got = file(worker, here, at_key(K, "collection:grab/inbox"))
    except errors.Fail as e: got = e.msg
    C.add("2 here it holds: one without the field is refused", "shape not met" in str(got), got)

    # ---- 3
    secret = B.node(other, "secret", {"kind": "Memo"})
    team = {"key": "group:mine/team", "body": {"kind": "Group", "name": "Team"}, "links": [{"kind": "in", "dst_key": "setup:mine/1.0.0"}], "grants": []}
    rec = lambda **k: dict({"key": "memo:mine/x", "body": {"kind": "Note"}, "links": [], "grants": []}, **k)
    for says, more in (("sight of a record from above", [rec(grants=[{"kind": "see", "holder": other}])]),
                       ("a filing into the collection from above that is no box", [rec(links=[{"kind": "in", "dst": at_key(P, "setup:loop/1.0.0")}])]),
                       ("the place above as a member of its own group", [team, rec(links=[{"kind": "member", "dst": P}])])):
        was = B.last(); a = ask(maker, K, package("Mine", "Mine", more=more)); C.add("3 refused: " + says, not well(a) and B.last() == was, a if isinstance(a, tuple) else a["in_the_way"])
    keeper = str(w.one("SELECT core_keeper(%s)", (K,)))
    C.add("3 the keeper may change nothing above or beside", not any(w.run(keeper, "SELECT core_may_change(%s)", (x,))[0][0] for x in (P, N, secret, inbox)))
    C.add("3 nobody has the keeper in hand, not the one who made the place either", not any(w.run(x, "SELECT core_may_change(%s)", (keeper,))[0][0] for x in (maker, worker, owner, other)))

    # a package as the packages of this repository are: a group and an identity of its own, an automation, rights for the operators
    notes = whole(); a = ask(maker, K, notes, only_try=True); C.add("3 a whole package goes in at a group, its automation too", well(a) and "do_not_run" not in a, a)
    C.add("3 who gains by it: nobody outside the place", isinstance(a, dict) and not [x for x in a["access"] if x["who"] in (N, other, owner, P, ALL)], a.get("access") if isinstance(a, dict) else a)
    print("3 access:", J(a["access"]) if isinstance(a, dict) else a)
    a = ask(maker, K, notes); C.add("3 and it is written", well(a), a)
    his = at_key(K, "collection:notes/inbox"); team = at_key(K, "group:notes"); C.add("3 its group sees its collection here", w.one("SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 2)", (team, his)))
    C.add("3 and reaches nothing of a neighbour, nor a neighbour it", not any(sees(other, x) for x in (his, team)) and not any(w.run(at_key(K, "group:notes"), "SELECT core_may_see(%s)", (x,))[0][0] for x in (N, secret, memo)))

    # ---- 4
    good = B.node(worker, "good", {"kind": "Signal", "line": "written here"}); C.add("4 before: a record in the box of the package from above", file(worker, good, inbox) is True)
    box = w.run(worker, "SELECT core_box_read(%s)::text", (inbox,))[0][0]
    before = tools(worker); w.unlink(owner, K, P, MEMBER)
    C.add("4 the place left: what came from above is offered no more, its own is", "new_signal" in before and tools(worker) == ["new_memo"], (before, tools(worker)))
    C.add("4 what was written is there and its people read it", sees(worker, good) and sees(maker, good) and not sees(owner, good) and not sees(other, good))
    C.add("4 a right to the package above is gone with it", not sees(worker, inbox) and not sees(worker, at_key(P, "tool:loop/new")))
    C.add("4 its own kind goes on", "shape not met" in str(file(worker, B.node(worker, "again", {"kind": "Memo"}), at_key(K, "collection:grab/inbox"))))
    a = ask(maker, K, package("After", "After")); C.add("4 and it puts in force as before", well(a), a)
    was = B.last(); a = ask(maker, K, package("Needs", "Needs", uses={"Loop": "^1.0"}))
    C.add("4 but nothing that needs the package it left, and nothing is written", isinstance(a, tuple) and a[1] == "apply_in_the_way" and "uses Loop" in a[2] and B.last() == was, a)
    w.link(owner, maker, P, 3); w.link(maker, K, P, MEMBER); w.run(owner, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3 RETURNING 1", (maker, P))
    C.add("4 back again: the same box, with what was in it", w.run(worker, "SELECT core_box_read(%s)::text", (inbox,))[0][0] == box and "new_signal" in tools(worker))

    # ---- 5
    try: B.write(maker, [{"op": "end", "id": K, "reason": "over"}]); ended = True
    except errors.Fail as e: ended = e.msg
    C.add("5 the one who made it ends the place", ended is True, ended)
    for says, who in (("the one who made it", maker), ("a member", worker), ("the one above", owner)):
        was = B.last(); a = ask(who, K, package("Late", "Late")); C.add("5 refused to %s: nothing goes in at a place that is over" % says, isinstance(a, tuple) and a[0] == "42501" and B.last() == was, a)
    C.add("5 what its people wrote is still theirs", sees(worker, good) or w.run(worker, "SELECT count(*) FROM node WHERE id = %s", (good,))[0][0] == 1)
    C.add("5 nothing of it reaches the neighbour", around()["offered"] == ["new_signal"], around()["offered"])
    C.add("5 what was in force there goes on for a member, as with every group that is ended", tools(worker) == ["new_after", "new_memo", "new_signal"], tools(worker))
    w.run(worker, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1 RETURNING 1", (worker, K)); C.add("5 and ends for one who leaves", tools(worker) == [], tools(worker))

    # ---- 6
    def alone(n, install):
        """a person alone in a group of their own: what is left of the group, their collection and their records once they are erased"""
        me = w.person(n, J({"kind": "Person", "name": "alone"})); g = group(me, "own"); w.link(me, me, g, MEMBER)
        c = B.node(me, "c", {"kind": "Collection", "name": "mine"}); w.link(me, g, c, 3); mine = [g, c]
        every = at_key(ALL, "collection:every/inbox")
        if install == "every": mine.append(B.node(me, "w", {"kind": "Every", "line": "private words"})); C.add("6 a record is filed in everyone's", file(me, mine[-1], every) is True); mine.append(w.run(me, "SELECT core_box_read(%s)::text", (every,))[0][0]); install = False
        if install:
            r = ask(me, g, whole(), package("Diary", "Diary")); C.add("6 a release goes in at a group of one", well(r), r)
            mine += [at_key(g, k) for k in ("collection:diary/inbox", "setup:diary/1.0.0", "installed:diary", "tool:diary/new", "collection:notes/inbox", "group:notes")] + [str(w.one("SELECT core_keeper(%s)", (g,)))]
        for k, dst in (("x", at_key(g, "collection:diary/inbox") if install else c), ("y", c), ("z", None)):
            mine.append(B.node(me, k, {"kind": "Diary", "line": "private words"}))
            if dst: C.add("6 a record is filed", file(me, mine[-1], dst) is True)
        if install: mine.append(w.run(me, "SELECT core_box_read(%s)::text", (at_key(g, "collection:diary/inbox"),))[0][0])
        erase(w, me)
        return w.rows("SELECT id::text, left(body, 80) FROM node WHERE id = ANY (%s::uuid[]) AND body <> '{\"kind\":\"Erased\"}'", (mine,)) + w.rows("SELECT id::text FROM core_place WHERE id = %s", (g,))
    a = alone(9981, False); C.add("6 with nothing in force at their group all of it goes", a == [], a)
    a = alone(9982, True); C.add("6 and with a release in force there too, what the release put there with it", a == [], a)

    # ---- 7
    last, heir = w.person(9983, J({"kind": "Person", "name": "last"})), w.person(9984, J({"kind": "Person", "name": "heir"}))
    G = group(last, "team"); w.link(last, last, G, MEMBER); w.join(last, heir, G); a = ask(last, G, package("Team", "Team")); C.add("7 a release goes in", well(a), a)
    a = w.act(last, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (last, G)); C.add("7 the last person who may change the group cannot give that up, a keeper there or not", "no change link" in str(a), a)
    said = B.node(heir, "said", {"kind": "Team", "line": "a colleague's"}); C.add("7 a colleague files there", file(heir, said, at_key(G, "collection:team/inbox")) is True)
    w.link(last, heir, G, 3); erase(w, last)
    C.add("7 the maker is erased: the colleague keeps the group and what they wrote", sees(heir, said) and tools(heir) == ["new_team"], tools(heir))
    a = ask(heir, G, package("Next", "Next")); C.add("7 and puts in force there now", well(a), a)
    only, stays = w.person(9985, J({"kind": "Person", "name": "only"})), w.person(9986, J({"kind": "Person", "name": "stays"}))
    H = group(only, "left"); w.link(only, only, H, MEMBER); w.join(only, stays, H); a = ask(only, H, package("Left", "Left")); before = w.one("SELECT locked FROM core_stranded()")
    erase(w, only); C.add("7 with nobody to take it on the core's own report counts the group as one that nobody may change", w.one("SELECT locked FROM core_stranded()") > before and not w.run(stays, "SELECT core_may_change(%s)", (H,))[0][0], (before, w.one("SELECT locked FROM core_stranded()")))

    # ---- 8
    B.node(B.op, "operator:limits", json.loads(limits_text())); B.write(B.op, [{"op": "link", "src": ALL, "dst": B.id("operator:limits"), "kind": "see"}]); limits.read()
    a = ask(B.op, ALL, package("Every", "Every")); C.add("8 the operator puts in force a collection that every place keeps for itself", well(a), a)
    both = w.person(9987, J({"kind": "Person", "name": "both"})); G1, G2 = group(both, "one"), group(both, "two"); w.link(both, both, G1, MEMBER); w.link(both, both, G2, MEMBER)
    top = at_key(ALL, "collection:every/inbox"); n1, n2 = (B.node(both, "e%d" % i, {"kind": "Every", "line": "x"}) for i in (1, 2))
    def refused(f):
        try: return f()
        except errors.Fail as e: return (e.status, e.extra.get("reason"), sorted(e.extra.get("places", [])))
    a = refused(lambda: B.write(both, [{"op": "link", "src": n1, "dst": top, "kind": "in"}])); C.add("8 a person in two groups files there: 409, and the two are named", a == (409, "which_place", sorted([G1, G2])), a)
    a = refused(lambda: find.find(both, {"in": [top]})); C.add("8 a search answers the same", a == (409, "which_place", sorted([G1, G2])), a)
    a = refused(lambda: B.write(both, [{"op": "link", "src": n1, "dst": top, "kind": "in", "at": G1}, {"op": "link", "src": n2, "dst": top, "kind": "in", "at": G2}]))
    found = lambda g: [x["id"] for x in find.find(both, {"in": [top], "at": [g]})["results"]]
    C.add("8 with the place named both go where they belong", isinstance(a, list) and (found(G1), found(G2)) == ([n1], [n2]), a)
    a = refused(lambda: B.write(both, [{"op": "link", "src": n1, "dst": top, "kind": "in", "at": N}])); C.add("8 a place they do not work in is refused", isinstance(a, tuple) and a[0] == 403, a)

    # ---- 9
    up, low = w.person(9988, J({"kind": "Person", "name": "up"})), w.person(9989, J({"kind": "Person", "name": "low"}))
    U, L = group(up, "upper"), group(low, "lower"); w.link(up, low, U, 3); w.link(low, L, U, MEMBER); w.link(up, up, U, MEMBER); w.link(low, low, L, MEMBER)
    a = ask(low, L, package("Low", "Sig")); C.add("9 a kind of the lower place", well(a), a)
    shared = [{"key": "collection:up/shared", "body": {"kind": "Collection", "name": "Shared"}, "links": [{"kind": "in", "dst_key": "setup:up/1.0.0"}], "grants": [{"kind": "change", "holder": ALL}]}]
    a = ask(up, U, package("Up", "Sig", field="other", more=shared)); C.add("9 the place above takes the name, and shares a collection", well(a), a)
    def make(key, body, *at):
        try: B.write(low, [{"op": "node", "key": key, "body": body, "as": "x"}] + [{"op": "link", "src": "$x", "dst": d, "kind": "in"} for d in at]); return True
        except errors.Fail as e: return e.msg
    inbox, shared = at_key(L, "collection:low/inbox"), at_key(U, "collection:up/shared")
    a = make("s1", {"kind": "Sig", "line": "1"}, inbox); C.add("9 below, its own kind holds", a is True, a)
    a = make("s2", {"kind": "Sig", "line": "1"}, inbox, shared); C.add("9 a record that does not fit the kind above does not go into what is shared there", "shape not met" in str(a), a)
    a = make("s3", {"kind": "Sig", "other": "1"}, shared); C.add("9 one that fits does", a is True, a)

    a = ask(B.op, ALL, package("Third", "Sig", field="third")); C.add("9 everyone gets the name too", well(a), a)
    a = make("s4", {"kind": "Sig", "line": "1"}, inbox); C.add("9 a new record below is still met with the kind there", a is True, a)
    a = make("s5", {"kind": "Sig", "third": "1"}, inbox); C.add("9 and one that fits everyone's only is refused there", "shape not met" in str(a), a)
    a = make("s6", {"kind": "Sig", "line": "1"}); C.add("9 one that is filed nowhere is met with everyone's", "shape not met" in str(a), a)
    a = make("s7", {"kind": "Sig", "third": "1"}); C.add("9 and is made when it fits that", a is True, a)
    a = refused(lambda: batch.write(low, [{"op": "node", "key": "s8", "body": {"kind": "Sig", "line": "1"}}], dry=True)); C.add("9 a dry run says so too", isinstance(a, tuple) and a[0] == 409, a)
    a = refused(lambda: B.write(other, [{"op": "node", "key": "s9", "body": {"kind": "Sig", "line": "1"}}])); C.add("9 outside those places everyone's holds at once", isinstance(a, tuple) and a[0] == 409, a)

    # ---- 10
    a = ask(both, G2, package("Leans", "Leans", uses={"Third": "^1.0"})); C.add("10 a package in anybody's group uses one that is everyone's", well(a), a)
    a = ask(B.op, ALL, dict(package("Third", "Sig", field="third"), records=[])); C.add("10 the operator ends that one all the same, and is told how many use it", well(a) and a.get("used_below") == [{"package": "Third", "packages": 1}], a)
    a = alone(9990, "every"); C.add("6 what is filed in the box of a collection that is everyone's goes too", a == [], a)
    text = whole(automation={"trigger": {"on": "fact", "kind": "Note", "fact_kind": "hook"}}); text["records"] = [dict(r, body=json.dumps(r["body"])) for r in text["records"]]
    a = ask(both, G1, text); C.add("10 a release whose bodies come as text names the automation that does not run there too", well(a) and [x["key"] for x in a.get("do_not_run", [])] == ["automation:notes/file"], a)
    a = ask(up, U, package("Base", "Base")); b = ask(low, L, package("Rests", "Rests", uses={"Base": "^1.0"})); C.add("10 a package below uses one of the place above", well(a) and well(b), (a, b))
    a = ask(up, U, dict(package("Base", "Base"), records=[])); C.add("10 the place above ends that one all the same, and is told so too", well(a) and a.get("used_below") == [{"package": "Base", "packages": 1}], a)

    # ---- 11
    mate, guest = w.person(9991, J({"kind": "Person", "name": "mate"})), w.person(9992, J({"kind": "Person", "name": "guest"})); w.join(low, mate, L)
    his, hers = B.node(mate, "own", {"kind": "Collection", "name": "a colleague's"}), B.node(guest, "own", {"kind": "Collection", "name": "somebody else's"})
    w.link(mate, low, his, 3); w.link(guest, low, hers, 3)
    a = make("t1", {"kind": "Sig", "line": "1"}, inbox, his); C.add("11 a record that fits the kind of its place goes into a colleague's collection too", a is True, a)
    a = make("t2", {"kind": "Sig", "line": "1"}, inbox, hers); C.add("11 but not into that of somebody who is in no such place: everyone's holds there", "shape not met" in str(a), a)
    a = ask(low, L, package("Open", "Opened", more=[{"key": "collection:open/desk", "body": {"kind": "Collection", "name": "Desk"}, "links": [{"kind": "in", "dst_key": "setup:open/1.0.0"}], "grants": [{"kind": "change", "holder": ALL}]}])); C.add("11 a package with a desk", well(a), a)
    a = ask(B.op, ALL, package("Same", "Opened", field="else")); C.add("11 everyone gets that name later", well(a), a)
    desk = at_key(L, "collection:open/desk"); letter = B.node(low, "letters", {"kind": "Collection", "name": "letters"}); w.link(low, guest, letter, 3)
    try: B.write(low, [{"op": "link", "src": letter, "dst": desk, "kind": "in"}]); B.write(guest, [{"op": "node", "body": {"kind": "Opened", "line": "from outside"}, "as": "x"}, {"op": "link", "src": "$x", "dst": letter, "kind": "in"}]); a = True
    except errors.Fail as e: a = e.msg
    C.add("11 somebody from outside who may file there files what holds there", a is True, a)
    keeper = str(w.one("SELECT core_keeper(%s)", (L,))); own = B.node(guest, "kept", {"kind": "Collection", "name": "mine"}); w.link(guest, keeper, own, 3)
    a = w.act(guest, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (guest, own)); C.add("11 the keeper of a group is nobody one can leave a record to", "no change link" in str(a), a)
    one = w.person(9995, J({"kind": "Person", "name": "one"})); Q = group(one, "left"); w.link(one, one, Q, MEMBER); w.join(one, mate, Q); w.link(one, mate, Q, 3)
    a = ask(one, Q, package("Left", "Left")); C.add("11 the one who made a group puts a package in force there", well(a), a)
    w.act(one, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (one, Q)); a = ask(one, Q, package("Left", "Left", field="more")); C.add("11 but not once they left it, and may still change it", isinstance(a, tuple) and a[0] == "42501", a)
    a = ask(mate, Q, package("Left", "Left", field="more")); C.add("11 nor does another member then", isinstance(a, tuple) and a[0] == "42501", a)
    w.link(one, one, Q, MEMBER); a = ask(one, Q, package("Left", "Left", field="more")); C.add("11 back in it, they do again", well(a), a)
    goes, sees_it = w.person(9993, J({"kind": "Person", "name": "goes"})), w.person(9994, J({"kind": "Person", "name": "sees"})); R = group(goes, "seen"); w.link(goes, goes, R, MEMBER)
    a = ask(goes, R, package("Seen", "Seen")); w.link(goes, sees_it, R, 2); erase(w, goes); C.add("11 a group that somebody else could see stays when its maker is erased", well(a) and w.one("SELECT count(*) FROM node WHERE id = %s", (R,)) == 1, a)
    C.add("11 but no kind holds of a setup that is gone", w.one("SELECT count(*) FROM landed_kind k WHERE NOT EXISTS (SELECT 1 FROM node n WHERE n.id = k.setup)") == 0)
    # ---- 12
    held = lambda: (w.one("SELECT count(*) FROM core_place p WHERE NOT EXISTS (SELECT 1 FROM node n WHERE n.id = p.id) OR NOT EXISTS (SELECT 1 FROM node n WHERE n.id = p.keeper)"),
                    w.one("SELECT count(*) FROM core_boxes b WHERE (SELECT count(*) FROM node n WHERE n.id IN (b.of, b.place, b.box)) < 3"))
    C.add("12 no place and no box names a node that was removed, after every erase above", held() == (0, 0) and w.one("SELECT count(*) FROM core_boxes") > 0, held())
    C.add("12 nothing waits for its filing once a transaction is over", w.one("SELECT count(*) FROM core_waits") == 0)
    for n, col in enumerate(("of", "place", "box")):
        three = [str(uuid.uuid4()) for _ in range(3)]
        with w.su.transaction():                                       # bare nodes: no owner, no history, so that each goes alone
            w.su.execute("SET LOCAL session_replication_role = replica"); w.su.execute("SELECT set_config('core.caller', %s, true)", (owner,))
            for x in three: w.su.execute("INSERT INTO node (id, body) VALUES (%s, '{}')", (x,))
            w.su.execute("INSERT INTO core_boxes (of, place, box) VALUES (%s, %s, %s)", three); w.su.execute("INSERT INTO core_place (id, keeper) VALUES (%s, %s)", three[:2])
        w.su.execute("DELETE FROM node WHERE id = %s", (three[n],))
        C.add("12 a box goes with the node its «%s» names" % col, w.one("SELECT count(*) FROM core_boxes WHERE box = %s", (three[2],)) == 0)
        C.add("12 and a place with itself or its keeper, not with another node (%s)" % col, w.one("SELECT count(*) FROM core_place WHERE id = %s", (three[0],)) == (1 if n == 2 else 0))
    try: w.su.execute("SELECT core_nodes_stay(ARRAY[%s, %s]::uuid[])", (P, str(uuid.uuid4()))); a = "held"
    except psycopg.Error as e: a = e.sqlstate
    C.add("12 a row that would name a removed node is refused", a == "23503", a)
    with psycopg.connect(dsn("core_places_apart", "core_app", APP_PW)) as one:
        G = group(low, "held"); one.execute("SELECT set_config('core.caller', %s, true)", (low,)); w.link(low, low, G, MEMBER)
        one.execute("SELECT core_apply(%s::json, only_these => %s, at => %s)", (J([package("Held", "Held")]), ALL_CHANGES, G))      # its place is made here, and its transaction stays open
        try:
            with w.su.transaction(): w.su.execute("SET LOCAL lock_timeout = '300ms'"); w.su.execute("DELETE FROM node WHERE id = %s", (G,)); a = "removed"
        except psycopg.Error as e: a = e.sqlstate
        C.add("12 a group is not removed under the first release that goes in there", a == "55P03", a); one.rollback()
    x = str(uuid.uuid4())
    with w.su.transaction(force_rollback=True):                        # «Left» holds at a place alone, so a node of it waits for its filing
        w.su.execute("SELECT set_config('core.caller', %s, true)", (owner,))
        try:
            made = lambda: w.su.execute("INSERT INTO node (id, body) VALUES (%s, %s)", (x, J({"kind": "Left"})))
            made(); w.su.execute("SET LOCAL session_replication_role = replica")          # it goes with all that names it, as a node without a history
            w.su.execute("DELETE FROM link WHERE %s IN (src, dst)", (x,)); [w.su.execute("DELETE FROM %s WHERE %s = '%s'" % (of, by, x)) for of, by in (("fact", "node"), ("core_creator", "node"), ("node", "id"))]
            w.su.execute("SET LOCAL session_replication_role = origin"); made()
            a = [w.su.execute("SELECT count(*) FROM core_waits WHERE node = %s", (x,)).fetchone()[0]]
            w.su.execute("SET CONSTRAINTS b2_node_filed IMMEDIATE"); a.append(w.su.execute("SELECT count(*) FROM core_waits").fetchone()[0])
        except psycopg.Error as e: a = (e.sqlstate, e.diag.message_primary); raise psycopg.Rollback() from e
    C.add("12 a node made, removed and made again in one transaction waits once, and is asked once", a == [1, 0], a)
    finish("places_apart", C, "a place's own is its own, whatever is done beside it and to it")


if __name__ == "__main__": main()

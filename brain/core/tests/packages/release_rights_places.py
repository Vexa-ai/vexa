"""A change right a release gives stands for its own place. The package at "all" and at a group, each release giving a right on its own
place's record (x at "all", everyone in the group at the group). A version that leaves the right out, a version that drops the record,
and the package's end at one place take the right there and move nothing at the other, both ways round."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from any_depth import ALL_CHANGES, package
from release_written import *

B = Brain("core_rights_places"); w = B.w; owner, x = B.people[0], B.people[1]
K = B.node(owner, "place:here", {"kind": "Group", "name": "here"}); w.link(owner, owner, K, MEMBER)
AT = {"all": None, "group": K}
HOLDER = {"all": x, "group": K}      # a release at a group names its own people as everyone: the right is the group's


def release(v, give=True, pages=(0, 1), place="all"):
    ver = "%d.0.0" % v; inside = [{"kind": "in", "dst_key": "setup:mark/" + ver}]; seen = [{"kind": "see", "holder": ALL}]
    right = [{"kind": "change", "holder": x if place == "all" else ALL}] if give else []
    return package("Mark", "Mark", ver, more=[{"key": "page:mark/p%d" % i, "body": {"kind": "Page", "name": "p%d" % i, "v": v}, "links": inside,
                                             "grants": seen + (right if i == 0 else [])} for i in pages])


def ask(place, rel):
    me, at = (B.op, None) if place == "all" else (owner, K)
    where, there = (", at => %s", (at,)) if at else ("", ())
    try:
        return w.run(me, "SELECT core_apply(%s::json, only_these => %s" + where + ")", (J([rel]), ALL_CHANGES) + there)[0][0]
    except psycopg.Error as e:
        return (e.sqlstate, e.diag.message_primary)


def page(place):    # the place's own copy of the page; a group has none before its first install
    if place == "all": return B.id("page:mark/p0")
    keeper = w.one("SELECT core_keeper(%s)", (K,))
    return keeper and str(w.one("SELECT core_apply_id(%s, NULL, 'page:mark/p0')", (keeper,)))


holds = lambda place: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (HOLDER[place], page(place))) == 1


def step(name, place, rel, want):
    a = ask(place, rel); got = {p: holds(p) for p in AT}
    C.add("%s: %s" % (name, ", ".join("%s %s" % (p, "holds" if want[p] else "does not") for p in AT)), got == want, (got, str(a)[:300]))


step("in force at both, each giving its right", "all", release(1), {"all": True, "group": False})
step("... and at the group", "group", release(1, place="group"), {"all": True, "group": True})
step("at \"all\": a version that leaves the right out", "all", release(2, give=False), {"all": False, "group": True})
step("at \"all\": a version that gives it again", "all", release(3), {"all": True, "group": True})
step("at the group: a version that leaves the right out", "group", release(2, give=False, place="group"), {"all": True, "group": False})
step("at the group: a version that gives it again", "group", release(3, place="group"), {"all": True, "group": True})
step("at \"all\": a version that drops the record", "all", release(4, pages=(1,)), {"all": False, "group": True})
step("at the group: a version that drops the record", "group", release(4, pages=(1,), place="group"), {"all": False, "group": False})
step("at \"all\": the record back with the right", "all", release(5), {"all": True, "group": False})
step("at the group: the record back with the right", "group", release(5, place="group"), {"all": True, "group": True})
step("the package ends at \"all\"", "all", {"package": "Mark", "scope": "all", "version": "5.0.0", "records": []}, {"all": False, "group": True})
step("at \"all\" again", "all", release(6), {"all": True, "group": True})
step("the package ends at the group", "group", {"package": "Mark", "scope": "all", "version": "5.0.0", "records": []}, {"all": True, "group": False})
finish("release_rights_places", C, "a right a release gives is taken back only at its own place")

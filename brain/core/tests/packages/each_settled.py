"""Whether every place keeps its own of a collection is settled once something is filed in it (sql/packages/release-checks.sql core_release_apart).
  1 empty: a later release may begin it, and cease it
  2 filled: a release that begins it does not go in, a look says so too, and what was filed is seen by nobody more
  3 filled in a place's box: a release that ceases it does not go in
  4 a release that leaves it as it is goes in, filled or not"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from any_depth import ALL_CHANGES, package
from release_written import *


def of(name, each, ver):
    """the package with its inbox marked or not; not marked, only the operator sees it and files in it"""
    p = package(name, name, ver=ver); box = next(r for r in p["records"] if r["key"].startswith("collection:"))
    if not each: box["body"] = {k: v for k, v in box["body"].items() if k != "each"}; box["grants"], box["links"] = [], []
    return p


def main():
    B = Brain("core_each_settled"); w = B.w; ann, bob, _ = B.people
    def ask(p, look=False):
        try: return w.run(B.op, "SELECT core_apply(%s::json, only_try => %s, only_these => %s)", (J([p]), look, None if look else ALL_CHANGES))[0][0]
        except psycopg.Error as e: return e.diag.message_primary
    went = lambda a: isinstance(a, dict) and not a["in_the_way"]
    refused = lambda a: isinstance(a, str) and "has records in it" in a
    inbox = lambda name: str(w.one("SELECT core_apply_id(%s, NULL, %s)", (B.op, "collection:%s/inbox" % name.lower())))
    sees = lambda who, n: w.run(who, "SELECT core_may_see(%s)", (n,))[0][0]
    def file(who, name):
        n = B.node(who, "one of " + name, {"kind": name, "line": "1"}); B.write(who, [{"op": "link", "src": n, "dst": inbox(name), "kind": "in"}]); return n

    for ver, each, says in (("1.0.0", False, "goes in"), ("1.0.1", True, "begins to be kept apart"), ("1.0.2", False, "ceases")):
        a = ask(of("Empty", each, ver)); C.add("1 an empty collection %s" % says, went(a), a)

    a = ask(of("Full", False, "1.0.0")); note = file(B.op, "Full"); C.add("2 what the operator files there is the operator's to see", went(a) and not sees(bob, note), a)
    a = ask(of("Full", True, "1.0.1")); C.add("2 a filled one does not begin", refused(a), a)
    a = ask(of("Full", True, "1.0.1"), look=True); C.add("2 a look says so", isinstance(a, dict) and [x["what"] for x in a["in_the_way"]] == ["apart"], a)
    C.add("2 and nobody more sees what was filed", not sees(bob, note))
    a = ask(of("Full", False, "1.0.2")); C.add("4 a release that leaves it goes in", went(a), a)

    a = ask(of("Boxed", True, "1.0.0")); note = file(ann, "Boxed"); C.add("3 somebody files in a box of their own", went(a) and sees(ann, note) and not sees(bob, note), a)
    a = ask(of("Boxed", False, "1.0.1")); C.add("3 with something in a box it does not cease", refused(a), a)
    a = ask(of("Boxed", True, "1.0.2")); C.add("4 and stays kept apart in a later release", went(a), a)
    finish("each-settled", C, "a collection's mark is settled by the first record in it")


if __name__ == "__main__": main()

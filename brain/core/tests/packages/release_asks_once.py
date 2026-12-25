"""An install asks once whether a record fits a kind that is about to refuse (sql/packages/release-checks.sql, core_release_fit), and answers letter by
letter what it answered when it asked twice (fit_asked_twice.sql), on the same database, digest and all.
  1 every record fits; one in thirty, and one in three, does not; only the type is not met; a record the caller may not see; a kind in force;
    a batch that changes nothing; a kind that is written once
  2 each record is asked once of the kind, where it was asked twice
  3 the function has the owner, the grants and the settings it had"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_checks import *

HERE = os.path.dirname(os.path.abspath(__file__)); N = 60
KIND = {"kind": "Kind", "name": "Slip", "shape": "Kind/2", "mode": "refuse", "fields": {"n": {"type": "number", "required": True}, "t": {"type": "string"}}}


def main():
    B = Brain("core_release_asks_once"); w, op = B.w, B.op; p0 = B.people[0]
    group = B.node(op, "operator:group", {"kind": "Group", "name": "operators"}); B.write(op, [{"op": "link", "src": op, "dst": group, "kind": "member"}])
    name = "core_release_fit(core_release_record[])"
    new = w.one("SELECT pg_get_functiondef(%s::regprocedure)", (name,))
    with open(os.path.join(HERE, "fit_asked_twice.sql")) as f: old = f.read()
    looks = lambda: w.rows("SELECT prosecdef, provolatile, proconfig, proowner::regrole::text, proacl::text, pg_get_function_result(oid) FROM pg_proc WHERE oid = %s::regprocedure", (name,))

    def use(text): w.su.execute("SET ROLE core_owner"); w.su.execute(text); w.su.execute("RESET ROLE")

    def slips(ver, fields=None, strict=None, **more):
        """a release with the refusing kind Slip, and with a strict type of that name when strict is given"""
        inside = [{"kind": "in", "dst_key": "setup:notes/" + ver}]
        recs = [dict({"key": "kind:Slip", "body": dict(KIND, fields=fields or KIND["fields"]), "links": inside, "grants": [SEE_ALL]}, **more)]
        if strict: recs.append({"key": "type:Slip", "body": {"kind": "Type", "name": "Slip", "strict": True, "fields": strict}, "links": inside, "grants": [SEE_ALL, OPERATORS]})
        return package(ver=ver, more=recs, setup={"kinds": ["Slip"]})

    def same(said, release, fit):
        """the look answers the same with either function, and what is expected of its fit: [(records, misfits)] of Slip"""
        a = B.apply([release]); use(old); b = B.apply([release]); use(new)
        got = [(f["records"], f["misfits"]) for f in a["fit"] if f["kind"] == "Slip"] if isinstance(a, dict) else a
        C.add("1 %s: the same answer" % said, isinstance(a, dict) and a == b, (a, b)); C.add("1 %s: what fits" % said, got == fit, got)
        return a

    ids = [B.node(op, "slip:%d" % i, {"kind": "Slip", "n": i, "t": "a"}) for i in range(N)]
    edit = lambda i, b: B.write(op, [{"op": "edit", "id": ids[i], "rev": w.one("SELECT rev FROM node WHERE id = %s", (ids[i],)), "body": dict({"kind": "Slip"}, **b)}])
    typed = {"n": {"type": "number", "required": True}, "t": {"type": "string", "max": 3}}

    # ---- 1
    same("every record fits the kind", slips("1.0.0"), [(N, 0)])
    same("every record fits the kind and the type", slips("1.0.0", strict=typed), [(N, 0)])
    for i in range(2): edit(i, {"n": i, "t": "too long"})
    a = same("one in thirty does not meet the type", slips("1.0.0", strict=typed), [(N, 2)]); C.add("1 and each is marked", len(a["marked"]) == 2, a["marked"])
    for i in range(20): edit(i, {"n": i, "t": "too long"})
    a = same("one in three does not meet the type", slips("1.0.0", strict=typed), [(N, 20)]); C.add("1 and each is marked, too", len(a["marked"]) == 20, a["marked"])
    edit(0, {"n": "x", "t": "too long", "odd": 1})
    same("a record the kind refuses: it goes in as a warning, and only the type is asked", slips("1.0.0", strict=typed), [(N, 20)])
    same("and with no type nothing is asked of the records", slips("1.0.0"), [])
    for i in range(20): edit(i, {"n": i, "t": "a"})
    theirs = B.node(p0, "hidden", {"kind": "Slip", "n": "x"})
    same("a record the caller may not see is refused by the kind", slips("1.0.0"), [])
    B.write(p0, [{"op": "edit", "id": theirs, "rev": 1, "body": {"kind": "Slip", "n": 1}}])
    same("a record the caller may not see fits, and is not counted", slips("1.0.0", strict=typed), [(N, 0)])
    same("a kind that is written once", slips("1.0.0", once=True, owns=[]), [(N, 0)])
    edit(1, {"n": "x"}); same("a kind that is written once, and a record it refuses", slips("1.0.0", once=True, owns=[]), [(N, 1)]); edit(1, {"n": 1, "t": "a"})

    # ---- 2, before the kind is in force
    def asked(text):
        use(text)
        with As(w.su, op) as x:
            x.execute("SET LOCAL track_functions = 'all'"); x.execute("SELECT core_apply(%s::json, only_try => true)", (J([slips("1.0.0")]),))
            return x.execute("SELECT coalesce(sum(calls), 0)::int FROM pg_stat_xact_user_functions WHERE funcname = 'core_release_misses'").fetchone()[0]
    twice, once = asked(old), asked(new); use(new)
    C.add("2 each record is asked once: %d for %d records, and was %d" % (once, N + 1, twice), once == N + 1 and twice == 2 * N + 1, (once, twice))   # the hidden one was asked once

    # ---- 1, in force
    done = B.put([slips("1.0.0", strict=typed)]); C.add("1 it goes in", isinstance(done, dict), done)
    a = same("a batch that changes nothing", slips("1.0.0", strict=typed), [(N, 0)]); C.add("1 it changes nothing", a["changes"] == [], a["changes"])
    other = dict(KIND["fields"], z={"type": "string", "required": True})
    same("the version in force with another kind: every record is asked", slips("1.0.0", fields=other), [(N, N)])
    same("the next version with that kind: a warning", slips("1.0.1", fields=other), [])
    same("the next version", slips("1.0.1", strict=typed), [(N, 0)])

    # ---- 3
    had = looks(); use(old); C.add("3 owner, grants and settings are the same", looks() == had and had[0][0] and had[0][3] == "core_owner", (had, looks())); use(new)


if __name__ == "__main__":
    main(); finish("release_asks_once", C, "an install asks once whether a record fits, and answers what it answered")

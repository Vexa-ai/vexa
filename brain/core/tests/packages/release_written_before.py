"""A version that was written and never came into force is put in force by the next install of it, and the answer says so before it is written
(sql/packages/release.sql, core_release_changes).
  1 the look names the setup and each record filed in it, and no access; a write that does not name `changed` is refused
  2 written, the version is in force, its kind and its declaration with it; nobody sees or changes anything more; sent again it changes nothing
  3 a version that was ended stays ended when the next one goes in, and an older one is refused
  4 the first install of a package, and an ordinary next version, say what they said
  5 a record that others filed in the setup that waited comes into force with it: it is said, by its key or its id, and is part of the digest, and so
    is its text; of one the caller may not see only the number is said; and another package in the same request says its own"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_checks import *

STANDING = ("landed", "landed_kind", "landed_decl", "landed_hold")


def main():
    B = Brain("core_release_written_before"); w, op = B.w, B.op
    # a version written beside the one in force is a Setup of its own: the per-version way (one_setup off); a kept Setup is never written apart
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', 'false') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
    group = B.node(op, "operator:group", {"kind": "Group", "name": "operators"}); B.write(op, [{"op": "link", "src": op, "dst": group, "kind": "member"}])
    in_force = lambda: w.one("SELECT setup::text FROM landed WHERE name = 'Notes' AND scope = %s", (ALL,))
    ended = lambda n: w.one("SELECT EXISTS (SELECT 1 FROM node_end WHERE node = %s)", (n,))
    rights = lambda: w.rows("SELECT src, dst, kind, until FROM link WHERE kind BETWEEN 1 AND 5 ORDER BY 1, 2, 3")
    declared = lambda: w.rows("SELECT key, value FROM landed_decl WHERE name = 'Notes' ORDER BY 1")
    keys_of = lambda a: sorted((x["key"], x["change"]) for x in a["changes"])

    def version(ver, value):
        inside = [{"kind": "in", "dst_key": "setup:notes/" + ver}]
        return package(ver=ver, setup={"kinds": ["Slip"]}, more=[
            {"key": "kind:Slip", "body": {"kind": "Kind", "name": "Slip", "shape": "Kind/2", "fields": {value: {"type": "number"}}}, "links": inside, "grants": [SEE_ALL]},
            {"key": "declaration:notes", "body": {"kind": "GlobalDeclaration", "key": "erase.keep:" + value, "value": True}, "links": inside, "grants": []}])

    def written_only(ver, value):
        """the version is written, and what a landing does is taken away again"""
        for t in STANDING: w.su.execute("CREATE TEMP TABLE keep_%s AS SELECT * FROM %s" % (t, t))
        a = B.put([version(ver, value)]); w.su.execute("SET session_replication_role = replica")
        for t in STANDING: w.su.execute("DELETE FROM %s" % t); w.su.execute("INSERT INTO %s SELECT * FROM keep_%s" % (t, t)); w.su.execute("DROP TABLE keep_%s" % t)
        w.su.execute("DELETE FROM link WHERE kind = 110 AND dst = %s", (B.id("setup:notes/" + ver),)); w.su.execute("RESET session_replication_role")
        return a

    # ---- 4
    first = B.put([version("1.0.0", "Aa")]); C.add("4 the first install names each record once, as new", isinstance(first, dict) and len(first["changes"]) == 10 and {x["change"] for x in first["changes"]} == {"new"}, first)
    look = B.apply([version("1.0.1", "Bb")])
    plain = [("automation:notes/file", "changed"), ("collection:notes/inbox", "changed"), ("declaration:notes", "changed"), ("installed:notes", "changed"),
             ("kind:Slip", "changed"), ("release:Notes@1.0.1", "new"), ("setup:notes/1.0.1", "new"), ("type:notes", "changed")]
    C.add("4 an ordinary next version names what is new and what changed", keys_of(look) == plain, keys_of(look))

    # ---- 1
    one, two = B.id("setup:notes/1.0.0"), B.id("setup:notes/1.0.1"); done = written_only("1.0.1", "Bb")
    C.add("1 the version is written and the one before is in force", isinstance(done, dict) and in_force() == one and declared() == [("erase.keep:Aa", True)], (done, in_force(), declared()))
    look, was = B.apply([version("1.0.1", "Bb")]), B.last()
    filed = [(k, "changed") for k in ("automation:notes/file", "collection:notes/inbox", "declaration:notes", "kind:Slip", "setup:notes/1.0.1", "type:notes")]
    C.add("1 the look names all that comes into force, and no access", isinstance(look, dict) and keys_of(look) == filed and look["access"] == [], look)
    a = B.apply([version("1.0.1", "Bb")], only=["new", "gains"]); C.add("1 it is a change that has to be named", isinstance(a, tuple) and a[1] == "apply_not_only_these" and B.last() == was and in_force() == one, a)

    # ---- 2
    had = rights(); done = B.apply([version("1.0.1", "Bb")], looked_at=look["digest"])
    C.add("2 the version is in force, with its kind and its declaration", isinstance(done, dict) and in_force() == two and declared() == [("erase.keep:Bb", True)]
          and w.rows("SELECT fields FROM landed_kind WHERE kname = 'Slip' AND NOT frozen") == [(["Bb"],)], (done, in_force(), declared()))
    C.add("2 every right, membership and filing is as it was", rights() == had)
    was = B.last(); a = B.apply([version("1.0.1", "Bb")], only=["new", "changed", "gone", "gains", "loses"]); C.add("2 sent again it changes nothing", isinstance(a, dict) and a["changes"] == [] and B.last() == was, a)

    # ---- 3
    three = B.id("setup:notes/1.0.2"); written_only("1.0.2", "Cc"); w.run_owner(op, "SELECT core_end(%s, 'retired')", (three,))
    a = B.put([version("1.0.3", "Dd")]); C.add("3 the next version goes in, and the ended one stays ended", isinstance(a, dict) and in_force() == B.id("setup:notes/1.0.3") and ended(three), a)
    a = B.apply([version("1.0.1", "Bb")]); C.add("3 an older version is refused, though it is here", isinstance(a, dict) and "older" in {x["what"] for x in a["in_the_way"]} and B.put([version("1.0.1", "Bb")])[1] == "apply_in_the_way", a)

    # ---- 5
    written_only("1.0.4", "Ee"); four, p0, p1 = B.id("setup:notes/1.0.4"), B.people[0], B.people[1]; look = B.apply([version("1.0.4", "Ee")])
    own = [(k.replace("1.0.1", "1.0.4"), c) for k, c in filed]; C.add("5 the version waits", keys_of(look) == own, look)
    byhand = B.node(p0, "kind:Slip", {"kind": "Kind", "name": "Byhand", "shape": "Kind/2", "fields": {"x": {"type": "string"}}}); B.write(p0, [{"op": "link", "src": op, "dst": byhand, "kind": "change"}]); w.link(op, byhand, four, 5)
    a = B.apply([version("1.0.4", "Ee")], looked_at=look["digest"]); C.add("5 what another files there changes the digest", isinstance(a, tuple) and a[1] == "apply_changed_since", a[:3])
    look = B.apply([version("1.0.4", "Ee")]); C.add("5 and is said by its id, for its key is another's", keys_of(look) == sorted(own + [(byhand, "changed")]), look)
    B.write(p0, [{"op": "edit", "id": byhand, "rev": 1, "body": {"kind": "Kind", "name": "Byhand", "shape": "Kind/2", "fields": {"y": {"type": "string"}}}}])
    a = B.apply([version("1.0.4", "Ee")], looked_at=look["digest"]); C.add("5 so does another text of it", isinstance(a, tuple) and a[1] == "apply_changed_since", a[:3])
    rest = B.node(op, "declaration:left", {"kind": "GlobalDeclaration", "key": "erase.keep:Ff", "value": True}); w.link(op, rest, four, 5); both = sorted(own + [(byhand, "changed"), ("declaration:left", "changed")])
    look = B.apply([version("1.0.4", "Ee")]); C.add("5 one of an earlier attempt is said by its key", keys_of(look) == both and look["access"] == [], look)
    two_of = B.apply([version("1.0.4", "Ee"), package("Tasks")]); of = lambda pkg: sorted((x["key"], x["change"]) for x in two_of["changes"] if x["package"] == pkg)
    C.add("5 with another package in the request each says its own", isinstance(two_of, dict) and of("Notes") == both and len(of("Tasks")) == 8 and {c for _, c in of("Tasks")} == {"new"}, two_of)
    a = B.apply([version("1.0.4", "Ee")], only=["new"]); C.add("5 a write that does not name `changed` stops", isinstance(a, tuple) and a[1] == "apply_not_only_these", a[:3] if isinstance(a, tuple) else a)
    a = B.apply([version("1.0.4", "Ee")], looked_at=look["digest"])
    C.add("5 what was said is what came into force", isinstance(a, dict) and in_force() == four and declared() == [("erase.keep:Ee", True), ("erase.keep:Ff", True)]
          and w.one("SELECT EXISTS (SELECT 1 FROM landed_kind WHERE kname = 'Byhand' AND NOT frozen AND setup = %s)", (four,)), (a, declared()))
    # nobody but its maker sees this setup
    st = B.node(p1, "setup:hidden", {"kind": "Setup", "name": "Hidden", "version": 1}); inside = B.node(p1, "in hidden", {"kind": "Page"}); w.link(p1, inside, st, 5)
    p = J({"landing": True, "setup": st, "plan": [{"id": st, "state": "same", "unend": False, "links": [], "grants": []}], "beside": [], "ended": []})
    said = lambda who: [x["key"] for x in w.run_owner(who, "SELECT core_release_changes('Hidden', '{}', %s::jsonb)", (p,))[0][0]]
    C.add("5 of what the caller may not see only the number is said", said(B.people[2]) == ["records filed in it that you may not see: 1"], said(B.people[2]))
    C.add("5 who made it reads its key", said(p1) == ["in hidden"], said(p1))


if __name__ == "__main__":
    main(); finish("release_written_before", C, "a version that was only written comes into force with the next install, and is said")

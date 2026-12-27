"""What the database asks of a release before it writes it, and what it writes besides the records (sql/packages/release-checks.sql, release.sql), one by
one, on two small packages.
  1 names stand for ids; what is sent again writes nothing; what was looked at goes in once
  2 each reason a release does not go in: older, needs, taken, declared, adopts, never_runs, closed; all of them at once, and nothing written
  3 a brain that changed since the look, and a kind of change that was not named, are refused
  4 what people edit is kept, and the fields a package owns still move
  5 records of others that do not fit any more are marked and nobody but the caller may change them; they move on one stage at a time;
    one an erase left that nobody may change is said and passed by
  6 what the last release had and this one has not: rights, sight, automations, contributions; and a package that ends
  7 what the answer says of access is what the links did"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_written import *
from lc import erase as erase_self

NOBODY = "00000000-0000-4000-8000-00000000dead"
SEE_ALL, OPERATORS = {"kind": "see", "holder": ALL}, {"kind": "change", "holder_key": "operator:group"}
IDENTITY = "@identity:automations:notes"


def package(name="Notes", ver="1.0.0", more=(), without=(), release=None, setup=None, uses=None, installed=None, **replace):
    """a release: its setup, a group that its identity is in, a type, a page, an automation, and what the brain keeps of the release"""
    low, rel, st = name.lower(), "%s@%s" % (name, ver), "setup:%s/%s" % (name.lower(), ver)
    n = [int(x) for x in ver.split(".")]; inside = lambda *k: [{"kind": "in", "dst_key": x} for x in (st,) + k]
    who = "@identity:automations:%s" % low
    recs = [
        {"key": st, "body": dict({"kind": "Setup", "shape": "Setup/1", "name": name, "version": n[0] * 10000 + n[1] * 100 + n[2], "tools": ["new_" + low], "owns": ["group:%s" % low, "automation-identity:@seed:automations:%s" % low]}, **(setup or {})), "links": [], "grants": [SEE_ALL, OPERATORS]},
        {"key": "group:%s" % low, "body": {"kind": "Group", "name": name}, "links": inside()[:0], "grants": []},
        {"key": "automation-identity:@seed:automations:%s" % low, "body": {"kind": "Identity", "name": low}, "links": [], "grants": []},
        {"key": "type:%s" % low, "body": {"kind": "Type", "name": name[:-1], "strict": True, "fields": {"title": {"type": "string", "required": True}, "pages": {"type": "number"}}}, "links": inside(), "grants": [SEE_ALL, OPERATORS]},
        {"key": "collection:%s/inbox" % low, "body": {"kind": "Collection", "name": "Inbox"}, "links": inside(), "grants": [{"kind": "change", "holder_key": who}, {"kind": "see", "holder_key": "group:%s" % low}]},
        {"key": "automation:%s/file" % low, "body": {"kind": "Automation", "name": low + ".file", "run_as": who, "scope": "@seed:collection:%s/inbox" % low, "steps": [{"action": "note"}]}, "links": inside(), "grants": [OPERATORS]},
        {"key": "release:" + rel, "body": dict({"kind": "PackageRelease", "package": name, "version": ver, "digest": rel, "types": [name[:-1]], "names": {"Type": [name[:-1]], "tool": ["new_" + low]},
                                                "members": [], "public": [], "contributions": [], "uses": uses or {}}, **(release or {})), "links": [], "grants": [SEE_ALL, OPERATORS]},
        {"key": "installed:" + low, "body": dict({"kind": "Installed", "package": name, "version": ver, "release": rel, "digest": rel}, **(installed or {})), "links": [], "grants": [SEE_ALL, OPERATORS]}]
    for d in recs:
        for k, b in replace.items():
            if d["key"].startswith(k + ":"): d["body"] = dict(d["body"], **b)
    out = {"package": name, "scope": "all", "version": ver, "records": [d for d in recs if d["key"].split(":")[0] not in without] + list(more)}
    if uses: out["uses"] = uses
    return out


def main():
    B = Brain("core_release_checks"); w, op = B.w, B.op; p0, p1, p2 = B.people
    group = B.node(op, "operator:group", {"kind": "Group", "name": "operators"}); B.write(op, [{"op": "link", "src": op, "dst": group, "kind": "member"}])
    ways = lambda a: sorted({x["what"] for x in (a["in_the_way"] if isinstance(a, dict) else [{"what": str(a)}])})
    text = lambda k, s=None: w.one("SELECT body FROM node WHERE id = %s", (B.id(k, s),))
    body = lambda k: json.loads(text(k)); link = lambda s, d, k: w.one("SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = %s)", (s, d, k))
    in_force = lambda name: w.one("SELECT setup::text FROM landed WHERE name = %s AND scope = %s", (name, ALL))   # the package's Setup in force
    ended = lambda n: w.one("SELECT EXISTS (SELECT 1 FROM node_end WHERE node = %s)", (n,)); says = lambda n, k: [r[0] for r in w.rows("SELECT body FROM fact WHERE node = %s AND body->>'kind' = %s ORDER BY id", (n, k))]

    def put(name, *releases):
        a = B.put(list(releases)); C.add(name, isinstance(a, dict), a if isinstance(a, dict) is False else None); return a if isinstance(a, dict) else {}

    def refused(name, what, *releases, why=""):
        was = B.state(); a = B.apply(list(releases)); b = B.apply(list(releases), looked_at=a["digest"]) if isinstance(a, dict) else a
        C.add(name, ways(a) == what and b[:2] == ("23514", "apply_in_the_way") and why in b[2] and B.state() == was, (a["in_the_way"] if isinstance(a, dict) else a, b[:3]))

    # ---- 1
    was = B.last(); look = B.apply([package()]); C.add("1 a look writes nothing", isinstance(look, dict) and B.last() == was and look.get("dry_run"), look)
    done = B.apply([package()], looked_at=look["digest"]); C.add("1 what was looked at goes in, and answers the same", isinstance(done, dict) and {k: v for k, v in look.items() if k != "dry_run"} == done, done)
    a = body("automation:notes/file"); me = B.id("automation-identity:" + B.id("automations:notes"))
    C.add("1 names stand for ids", (a["run_as"], a["scope"]) == (me, B.id("collection:notes/inbox")), a)
    C.add("1 every record is new", len(done["changes"]) == 8 and {x["change"] for x in done["changes"]} == {"new"}, done["changes"])
    was = B.last(); again = B.apply([package()], only=["new"]); C.add("1 sent again it writes nothing", isinstance(again, dict) and not again["changes"] and not again["access"] and B.last() == was, again)
    again = B.apply([package()], looked_at=look["digest"]); C.add("1 the digest of the first look goes in once", again[:2] == ("23514", "apply_changed_since") and B.last() == was, again[:3])
    x = package(more=[{"key": "memo", "body": {"kind": "Memo", "literal": "@seed:nowhere"}, "literal": True, "space": "group:notes", "links": [{"kind": "in", "dst_key": "setup:notes/1.0.1"}]},
                      {"key": "memo2", "body": {"kind": "Memo", "at": "@space{group:notes|memo}", "all": "@seed{collection:notes/inbox}"}, "links": [{"kind": "in", "dst_key": "setup:notes/1.0.1"}]}], ver="1.0.1")
    B.write(op, [{"op": "link", "src": op, "dst": B.id("group:notes"), "kind": "member"}])
    put("1 a key in a group's names, and a text that is left as it is", x)
    C.add("1 the two texts", json.loads(text("memo", B.id("group:notes")))["literal"] == "@seed:nowhere" and body("memo2")["at"] == B.id("memo", B.id("group:notes")) and body("memo2")["all"] == B.id("collection:notes/inbox"))

    # ---- 2
    refused("2 older: a newer version is in force", ["older"], package())
    refused("2 older: the same version with other contents", ["older"], package(ver="1.0.1", release={"digest": "other"}))
    refused("2 needs: a name, a package, a version, all said", ["needs"], package("Tasks", uses={"Notes": "^2.0.0", "Mail": "1.0"}, more=[{"key": "odd", "body": {"kind": "Memo", "x": "@seed:nobody:here"}, "links": [{"kind": "in", "dst_key": "setup:tasks/1.0.0"}]}]), why="nobody:here")
    refused("2 taken: a type of another package", ["taken"], package("Tasks", release={"names": {"Type": ["Note"], "tool": ["new_notes"]}}), why="Notes")
    refused("2 taken: a record of another package", ["taken"], package("Tasks", more=[{"key": "type:notes", "body": {"kind": "Type", "name": "Task2"}, "links": [{"kind": "in", "dst_key": "setup:tasks/1.0.0"}]}]))
    declares = lambda st: {"key": "declaration:" + st, "body": {"kind": "GlobalDeclaration", "key": "erase.keep:notes", "value": True}, "links": [{"kind": "in", "dst_key": st}]}
    put("2 a package declares a key", package(ver="1.0.2", more=[declares("setup:notes/1.0.2")]))
    refused("2 declared: another package's", ["declared"], package("Tasks", more=[dict(declares("setup:tasks/1.0.0"), key="declaration:tasks")]))
    refused("2 never_runs: a scope its identity may not change", ["never_runs"], package("Tasks", automation={"scope": "@seed:collection:notes/inbox"}))
    refused("2 never_runs: a connection that is not filed there", ["needs", "never_runs"], package("Tasks", automation={"trigger": {"on": "fact", "kind": "Connection"}, "when": {"all": [{"path": "fact.connection", "op": "eq", "value": "mail"}]}, "extra": "@seed:nobody"}))
    B.node(p0, "x", {"kind": "Note", "title": "one"})
    B.node(op, "group:tasks", {"kind": "Group", "name": "mine"})
    joins = [["automation-identity:%s" % B.id("automations:tasks"), "group:tasks"]]
    refused("2 adopts: a group that was there before", ["adopts"], package("Tasks", without=("group",), release={"members": joins}), why="was here before")
    shut = package("Vault", more=[{"key": "vault:box", "body": {"kind": "Collection", "name": "Box"}, "links": [{"kind": "in", "dst_key": "setup:vault/1.0.0"}], "grants": [{"kind": "change", "holder_key": "@identity:automations:vault"}], "closed": {}}])
    refused_first = B.apply([shut]); C.add("2 a closed collection made now", ways(refused_first) == [], refused_first)
    # filed in its own setup, it is read by whoever reads the setup: so the package lists it instead
    shut["records"][-1]["links"] = []; shut["records"][0]["body"]["owns"].append("vault:box"); put("2 closed, and nobody else holds it", shut)
    B.write(op, [{"op": "link", "src": p0, "dst": B.id("vault:box"), "kind": "see"}])
    refused("2 closed: somebody else could read it", ["closed"], shut, why=p0)
    hidden = lambda n: not w.run(op, "SELECT core_may_see(%s)", (n,))[0][0]
    held = lambda: (w.rows("SELECT src, dst, kind, until, by FROM link WHERE src = %s OR dst = %s ORDER BY 1, 2, 3", (p0, p0)), w.one("SELECT body FROM node WHERE id = %s", (p0,)))
    shut["records"][-1]["closed"] = {p0: []}; had = held(); C.add("2 closed: the operator does not see the person it names", hidden(p0))
    put("2 closed: a person it names, who holds it already and is not seen, is not in the way", shut)
    C.add("2 closed: and has and is what it was before", held() == had and hidden(p0), held())
    shut["records"][-1]["closed"] = {p0: [], p1: []}; a = B.apply([shut]); C.add("2 closed: one who does not hold it is told as one that is not there", [x["why"].replace(p1, "?") for x in a["in_the_way"]] == ["vault:box is closed, and its holder ? is not there or not yours to see"], a["in_the_way"])
    shut["records"][-1]["closed"] = {p0: [], NOBODY: []}; b = B.apply([shut]); C.add("2 closed: and in the same words", [x["why"].replace(NOBODY, "?") for x in b["in_the_way"]] == [x["why"].replace(p1, "?") for x in a["in_the_way"]], b["in_the_way"])
    theirs = B.node(p0, "circle", {"kind": "Group", "name": "p0's"}); B.write(p0, [{"op": "link", "src": p0, "dst": theirs, "kind": "member"}])
    B.write(op, [{"op": "link", "src": theirs, "dst": B.id("vault:box"), "kind": "see"}]); told = []
    for members in ([p0], [p1], []):
        shut["records"][-1]["closed"] = {p0: [], theirs: members}; told.append(B.apply([shut])["in_the_way"])
    C.add("2 closed: who is in a group the operator may not see is not told, whatever is guessed", told[0] == told[1] == told[2] and "not yours to see" in told[0][0]["why"], told)
    shut["records"][-1]["closed"] = {p0: []}; refused("2 closed: a group it does not name, beside a person it names", ["closed"], shut, why=theirs)
    sees_mail = lambda: package("Mail", more=[{"key": "mail:box", "body": {"kind": "Collection", "name": "Mail"}, "links": [{"kind": "in", "dst_key": "setup:mail/1.0.0"}], "grants": [{"kind": "see", "holder_key": "@broker"}]}])
    refused("2 needs: the broker, when neither the setting nor the deployment names one", ["needs"], sees_mail(), why="@broker")
    def deployed(broker):   # a look, as the API asks when the deployment names this broker
        with As(w.app, op) as x: x.execute("SELECT set_config('core.broker', %s, true)", (broker,)); return x.execute("SELECT core_apply(%s::json, only_try => true)", (J([sees_mail()]),)).fetchone()[0]
    sees = lambda a: {x["who"] for x in a["access"] if x["record"] == B.id("mail:box") and x["may"] == "see"}
    a = deployed(p1); C.add("2 needs: the broker the deployment names", not a["in_the_way"] and p1 in sees(a), a["in_the_way"] or a["access"])
    a = deployed(op); C.add("2 needs: never one with the operator's rights", ways(a) == ["needs"], a["in_the_way"])
    w.run(op, "SELECT core_setting_set('broker_identity', %s)", (J(p2),)); a = deployed(p1)
    C.add("2 needs: the setting goes before the deployment", not a["in_the_way"] and p2 in sees(a) and p1 not in sees(a), a["in_the_way"] or a["access"])
    w.run(op, "SELECT core_setting_set('broker_identity', 'null')")
    for key, rec in (("installed:vault", {"kind": "Installed", "package": "Tasks", "version": "1.0.0"}), ("setup:vault/1.0.0", {"kind": "Note", "name": "x"})):
        a = B.apply([package("Tasks", more=[{"key": key, "body": rec, "links": [{"kind": "in", "dst_key": "setup:tasks/1.0.0"}]}])]); C.add("2 the record %s is its package's own" % key, a[0] == "22023" and "another package" in a[2], a)

    # ---- 3
    nxt = package(ver="1.1.0", type={"fields": {"title": {"type": "string", "required": True}, "pages": {"type": "number"}, "by": {"type": "string"}}})
    look = B.apply([nxt]); B.write(op, [{"op": "edit", "id": B.id("type:notes"), "rev": w.one("SELECT rev FROM node WHERE id = %s", (B.id("type:notes"),)), "body": dict(body("type:notes"), hand=1)}]); was = B.last()
    late = B.apply([nxt], looked_at=look["digest"]); C.add("3 a record edited since the look", late[:2] == ("23514", "apply_changed_since") and B.last() == was, late[:3])
    less = B.apply([nxt], only=["new"]); C.add("3 a kind of change that was not named", less[:2] == ("23514", "apply_not_only_these") and "changed" in less[2] and B.last() == was, less[:3])
    for how in ({"only_try": True, "only": ["new"]}, {"looked_at": "x"}, {"only": ["all"]}): C.add("3 a call that says %s" % J(how), B.apply([nxt], **how)[0] == "22023")

    # ---- 4
    guide = lambda v, t: {"key": "guide:notes", "once": True, "owns": ["model"], "body": {"kind": "Guide", "text": t, "model": "m%s" % v, "version": "v1", "last_change": "made"}, "links": [{"kind": "in", "dst_key": "setup:notes/1.%s.0" % v}]}
    put("4 a record written once", package(ver="1.1.0", more=[guide(1, "ours")]))
    B.write(op, [{"op": "edit", "id": B.id("guide:notes"), "rev": 1, "body": dict(body("guide:notes"), text="theirs", version="v7")}])
    put("4 and a later release", package(ver="1.2.0", more=[guide(2, "ours again")])); g = body("guide:notes")
    C.add("4 the text stays, the field moves", (g["text"], g["model"], g["version"]) == ("theirs", "m2", "v8"), g)
    C.add("4 and the record says so", len(says(B.id("guide:notes"), "changed")) == 1)
    # ---- 5
    n = B.node(op, "x2", {"kind": "Note", "title": "two"}); B.write(op, [{"op": "link", "src": p1, "dst": n, "kind": "change"}, {"op": "link", "src": p2, "dst": n, "kind": "see"}])
    own = B.node(p0, "x3", {"kind": "Note", "title": "three"})
    strict = {"fields": {"title": {"type": "string", "required": True, "max": 2}, "pages": {"type": "number"}}}; kinds = {"key": "link:notes", "body": {"kind": "LinkKind", "name": "Supersedes", "code": 140}}
    v = lambda ver, **k: package(ver=ver, type=strict, more=[dict(kinds, links=[{"kind": "in", "dst_key": "setup:notes/" + ver}])], **k)
    look = B.apply([v("1.3.0")]); done = put("5 a type that a record does not fit", v("1.3.0"))
    C.add("5 the count, and who loses", [(f["records"], f["misfits"]) for f in done.get("fit", [])] == [(1, 1)] and [m["record"] for m in done["marked"]] == [n] and {"who": p1, "record": n, "may": "change", "moves": "loses"} in done["access"], (done.get("fit"), done.get("marked"), done.get("access")))
    C.add("5 marked, and read as before", [f["stage"] for f in says(n, "substrate")] == ["substrate"] and not link(p1, n, 3) and link(p2, n, 2) and link(op, n, 3))
    C.add("5 a record the caller may not see is not read, and not counted", link(p0, own, 3) and not says(own, "substrate"))
    look = B.apply([v("1.3.1")]); B.node(op, "x7", {"kind": "Note", "title": "ok"}); more = B.apply([v("1.3.1")])
    C.add("5 a record saved after the look that fits changes no digest", more["digest"] == look["digest"] and more["fit"][0]["records"] == look["fit"][0]["records"] + 1, (look["fit"], more["fit"]))
    x8 = B.node(op, "x8", {"kind": "Note", "title": "too long"}); C.add("5 one that does not fit does", B.apply([v("1.3.1")], looked_at=look["digest"])[:2] == ("23514", "apply_changed_since"))
    B.write(op, [{"op": "edit", "id": x8, "rev": 1, "body": {"kind": "Note", "title": "ok"}}])
    new = B.node(op, "x4", {"kind": "Note", "title": "2"}); B.write(op, [{"op": "link", "src": new, "dst": n, "kind": 140}])
    put("5 superseded", v("1.3.1")); put("5 and read by nothing else", v("1.3.2"))
    C.add("5 one stage at a time", [f["stage"] for f in says(n, "substrate")] == ["substrate", "elaborated", "marked for deletion"] and not ended(n), says(n, "substrate"))

    theirs = B.node(p0, "x5", {"kind": "Note", "title": "five"}); B.write(p0, [{"op": "link", "src": op, "dst": theirs, "kind": "change"}])
    look = B.apply([v("1.3.3")]); was = B.last(); got = B.apply([v("1.3.3")], looked_at=look["digest"]) if isinstance(look, dict) else look
    C.add("5 the right of who made a record is theirs to end: the release says so and writes nothing", ways(look) == ["misfits"] and got[:2] == ("23514", "apply_in_the_way") and link(p0, theirs, 3) and B.last() == was, (look, got[:3] if isinstance(got, tuple) else got))
    B.write(p0, [{"op": "edit", "id": theirs, "rev": 1, "body": {"kind": "Note", "title": "5"}}])
    gone = w.person(9970, J({"kind": "Person", "name": "p9"})); left = B.node(gone, "x9", {"kind": "Note", "title": "nine"})
    B.write(gone, [{"op": "link", "src": op, "dst": left, "kind": "see"}, {"op": "link", "src": p1, "dst": left, "kind": "see"}]); st, _ = erase_self(w, gone)
    done = put("5 a record an erase left that nobody may change does not fit", v("1.3.3"))
    C.add("5 it is said, passed by and not marked", st == "done" and {"record": left, "stage": "passed by"}.items() <= next((m for m in done.get("marked", []) if m["record"] == left), {}).items()
          and not says(left, "substrate") and not link(gone, left, 3) and not link(op, left, 3) and link(op, left, 2), (st, done.get("marked")))
    refusing = lambda ver: v(ver, setup={"kinds": ["Slip"]}); slip = {"kind": "Kind", "name": "Slip", "shape": "Kind/2", "mode": "refuse", "fields": {"n": {"type": "number", "required": True}}}
    def with_slip(ver):
        r = refusing(ver); r["records"].append({"key": "kind:Slip", "body": slip, "links": [{"kind": "in", "dst_key": "setup:notes/" + ver}], "grants": [SEE_ALL]}); return r
    odd = B.node(op, "x6", {"kind": "Slip", "n": "one"})
    put("5 a refusing kind that a record does not fit", with_slip("1.3.4")); C.add("5 goes in as a warning", "mode" not in body("kind:Slip"), body("kind:Slip"))
    B.write(op, [{"op": "edit", "id": odd, "rev": 1, "body": {"kind": "Slip", "n": 1}}])
    was = B.last(); again = B.apply([with_slip("1.3.4")], only=["new"]); C.add("5 and stays one while that release is in force", isinstance(again, dict) and not again["changes"] and B.last() == was, again)
    put("5 the next release", with_slip("1.3.5")); C.add("5 refuses, now that every record fits", body("kind:Slip").get("mode") == "refuse")

    # ---- 6
    B.node(op, "worker:automations", {"kind": "Collection", "name": "by hand"}); copy = B.node(op, "copy", {"kind": "Automation", "name": "notes.file", "run_as": me, "scope": B.id("collection:notes/inbox"), "steps": [{"action": "note"}]})
    w.link(op, copy, B.id("worker:automations"), 5); keeper = {"key": "keeper", "body": {"kind": "Automation", "name": "notes.keep", "run_as": me, "scope": "@seed:collection:notes/inbox", "steps": [{"action": "snapshot"}]}}
    r = v("1.3.6"); r["records"].append(dict(keeper, links=[{"kind": "in", "dst_key": "setup:notes/1.3.6"}])); put("6 an automation that was copied by hand", r)
    C.add("6 the copy is ended, and says why", ended(copy) and says(copy, "retired")[-1]["says"].startswith("replaced by release:Notes@1.3.6"))
    pub = {"key": "page:notes", "body": {"kind": "Page", "name": "p"}, "grants": [SEE_ALL]}; own_group = [["automation-identity:%s" % B.id("automations:notes"), "group:notes"]]
    member = {"kind": "member", "dst_key": "group:notes"}
    def full(ver, on):
        r = v(ver, release={"members": own_group if on else [], "public": ["page:notes"] if on else [], "contributions": ["contribution:notes/a"] if on else []})
        for d in r["records"]:
            if on and d["key"].startswith("automation-identity:"): d["links"] = [member]
        r["records"].append(dict(pub, links=[], grants=[SEE_ALL] if on else [])); r["records"][0]["body"]["owns"].append("page:notes")
        if not on: r["records"] = [d for d in r["records"] if not d["key"].startswith("automation:")]
        return r
    byhand = B.node(op, "x9", {"kind": "Automation", "name": "mine", "run_as": me, "scope": B.id("collection:notes/inbox"), "steps": [{"action": "note"}]}); bare = w.run(op, "SELECT core_node_new(%s)::text", (J(dict(body("x9"), name="mine too")),))[0][0]
    w.link(op, bare, in_force("Notes"), 5)
    put("6 with a membership and a public page", full("1.4.0", True)); B.node(op, "contribution:notes/a", {"kind": "Contribution", "package": "Notes"})
    C.add("6 they are there", link(me, B.id("group:notes"), 1) and link(ALL, B.id("page:notes"), 2))
    done = put("6 and without", full("1.5.0", False)); lost = {(x["who"], x["record"], x["may"]) for x in done.get("access", []) if x["moves"] == "loses"}
    C.add("6 they are gone, and the answer lists them", not link(me, B.id("group:notes"), 1) and not link(ALL, B.id("page:notes"), 2) and (ALL, B.id("page:notes"), "see") in lost and (me, B.id("group:notes"), "member") in lost, done.get("access"))
    C.add("6 the release before is not public any more, this one is", not link(ALL, B.id("release:Notes@1.4.0"), 2) and link(ALL, B.id("release:Notes@1.5.0"), 2))
    C.add("6 the automation and the contribution are retired, and say why", all(ended(B.id(k)) and says(B.id(k), "retired")[-1]["says"] == "retired by release:Notes@1.5.0" for k in ("automation:notes/file", "contribution:notes/a")))
    C.add("6 an automation that keeps copies stays, in no setup that is in force", not ended(B.id("keeper")) and not link(B.id("keeper"), B.id("setup:notes/1.4.0"), 5)
          and not w.one("SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 5 AND until IS NULL)", (B.id("keeper"), in_force("Notes"))))
    C.add("6 a record that a person filed in the setup is left alone", not ended(bare) and not ended(byhand))
    from_ = {"commit": "a" * 40, "patch_sha256": None, "files_sha256": "b" * 64}
    put("6 made from files", dict(package(ver="1.6.0"), source=from_)); said = says(B.id("installed:notes"), "package_installed")
    C.add("6 the files are kept beside the release", len(said) == 1 and said[0]["commit"] == "a" * 40 and said[0]["version"] == "1.6.0", said)
    user = package("Lists", uses={"Notes": "^1.6"}); put("6 a package that uses it", user)
    out = lambda name, ver: {"package": name, "scope": "all", "version": ver, "records": []}
    refused("6 a package in use does not end", ["needs"], out("Notes", "1.6.0"), why="Lists")
    last = in_force("Notes"); done = put("6 the two end together", out("Lists", "1.0.0"), out("Notes", "1.6.0"))
    C.add("6 what it brought is ended, what people wrote is not", ended(last) and all(ended(B.id(k)) for k in ("type:notes", "installed:notes", "installed:lists")) and not any(ended(x) for x in (n, own, B.id("release:Notes@1.6.0"))), done.get("changes"))
    st = "setup:pads/1.0.0"; pads = package("Pads", more=[{"key": "pads:keep", "body": dict(keeper["body"], name="pads.keep", run_as="@identity:automations:pads", scope="@seed:collection:pads/inbox"), "links": [{"kind": "in", "dst_key": st}]}]); put("6 a package with an automation that keeps copies", pads)
    mine = w.run(op, "SELECT core_node_new(%s)::text", (J({"kind": "Pad", "title": "a person's"}),))[0][0]; w.link(op, mine, B.id(st), 5)
    put("6 that ends", out("Pads", "1.0.0")); C.add("6 its automation that keeps copies stays, and so does what a person filed there", ended(B.id(st)) and ended(B.id("automation:pads/file")) and not ended(B.id("pads:keep")) and not ended(mine))
    for ver in ("1.0.0", "1.1.0", "1.2.0"): put("6 a package without a setup, " + ver, dict(package("Bare", ver, without=("setup", "type", "collection", "automation")), records=[dict(d, links=[]) for d in package("Bare", ver, without=("setup", "type", "collection", "automation"))["records"]]))
    C.add("6 each of its releases says which groups the package made", [body("release:Bare@" + x).get("groups_made") for x in ("1.0.0", "1.1.0", "1.2.0")] == [["group:bare"]] * 3, [body("release:Bare@" + x).get("groups_made") for x in ("1.0.0", "1.1.0", "1.2.0")])
    was = B.last(); again = B.apply([out("Notes", "1.6.0")], only=["gone"]); C.add("6 ended again it writes nothing", isinstance(again, dict) and not again["changes"] and B.last() == was, again)

    # ---- 7 two packages in one call, and access as the links moved
    before = {tuple(map(str, r)) for r in w.rows("SELECT src, dst, kind FROM link WHERE kind IN (2, 3)")}
    ahead = package("Shelves", more=[{"key": "shelf", "body": {"kind": "Memo"}, "links": [{"kind": "in", "dst_key": "setup:shelves/1.0.0"}, {"kind": "in", "dst_key": "collection:books/inbox"}]}])
    peers = package("Peers", more=[{"key": "peers:list", "body": {"kind": "Memo"}, "links": [{"kind": "in", "dst_key": "setup:peers/1.0.0"}],
                                    "grants": [{"kind": "see", "holder_key": "group:mates"}]}])
    mates = package("Mates", more=[{"key": "mates:note", "body": {"kind": "Memo"}, "links": [{"kind": "in", "dst_key": "setup:mates/1.0.0"}, {"kind": 100, "dst_key": "peers:list"}]}])
    looked = B.apply([peers, mates])
    C.add("7 looked at, two packages that name each other are in nobody's way, and nothing is written", isinstance(looked, dict) and looked["in_the_way"] == [] and not link(B.id("group:mates"), B.id("peers:list"), 2), looked if not isinstance(looked, dict) else looked["in_the_way"])
    done = put("7 two packages that name each other", peers, mates)
    C.add("7 the links between them are there", link(B.id("group:mates"), B.id("peers:list"), 2) and link(B.id("mates:note"), B.id("peers:list"), 100))
    C.add("7 the right that waited for the other package is in the answer", (B.id("group:mates"), B.id("peers:list"), "see") in {(x["who"], x["record"], x["may"]) for x in done.get("access", [])}, done.get("access"))
    was = B.last(); again = B.apply([peers, mates], only=["gone"]); C.add("7 the same two again: nothing", isinstance(again, dict) and not again["changes"] and B.last() == was, again)
    named = package("Named"); [r["body"].update(declares={"account.right:x:@identity:automations:named": {"kind": "see"}}) for r in named["records"] if r["body"]["kind"] == "Installed"]
    put("7 a name in the key of an object", named); was = B.last(); again = B.apply([named], only=["gone"])
    C.add("7 a name in the key of an object: the same again is nothing", isinstance(again, dict) and not again["changes"] and B.last() == was, again)
    odd = package("Books"); odd["package"] = "Shelves"; C.add("7 a setup of another name than its package", B.apply([odd])[0] == "22023")
    before = {tuple(map(str, r)) for r in w.rows("SELECT src, dst, kind FROM link WHERE kind IN (2, 3)")}
    done = put("7 two packages at once, one using the other", package("Books"), package("Shelves", uses={"Books": "1.0.0"}))
    after = {tuple(map(str, r)) for r in w.rows("SELECT src, dst, kind FROM link WHERE kind IN (2, 3)")}; gains = {(x["who"], x["record"]) for x in done.get("access", [])}
    told = {(s, d) for s, d, k in after - before if s not in (op, ALL, group)}
    C.add("7 every right given to anyone else is listed", told and told <= gains, (sorted(told - gains)[:3], len(told)))


if __name__ == "__main__":
    main(); finish("release_checks", C, "a release goes in when nothing stands in its way, and says everything that does")

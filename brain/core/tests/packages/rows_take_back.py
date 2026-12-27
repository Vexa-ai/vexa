"""What a release takes back when it is replaced, ends what it made, or is refused is the same whether the install reads names and hands
from their rows or from the history. Two brains get the same people and the same releases; one reads the history in every session.
After each step both answer the same and hold the same: records, ends, rights, filings, kinds and setups in force, names.
  1 a first version: a kind, a tool, a group it owns and holds, a collection in the group's names, pages filed in it, rights to a person
  2 a person edits one page and states on another; the operator renames one page by an alias
  3 a next version that drops the tool and two pages, changes the kind, moves the person's right to another person
  4 a release refused because it names a record another package holds; and one refused for a right the operator cannot give
  5 a version that brings nothing back, after which only what it names stays
  6 a package whose automation identity the release puts in the package's group: the membership, a refused release, the next version
    that drops the identity; another such package, and its end"""
import collections, json

from lib import *

C = Checks(); J = lambda o: json.dumps(o, default=str, sort_keys=True)


class Brain:
    def __init__(self, name, history):
        self.w = w = World(name); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
        if history:
            for c in (w.app, w.su): c.execute("SELECT set_config('core.pkg_rows', 'off', false)")
        self.op = w.person(9981, J({"kind": "Person", "name": "operator"}))
        w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (self.op,))
        self.x, self.y, self.z = (w.person(9982 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("x", "y", "z")))

    def apply(self, rel):
        try:
            d = self.w.run(self.op, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
            if d.get("changes"): self.w.run(self.op, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))
            return d
        except psycopg.Error as e:
            return (e.sqlstate, e.diag.constraint_name, e.diag.message_primary, e.diag.message_detail)

    def state(self):
        rows = lambda sql: sorted(J(list(r)) for r in self.w.rows(sql))
        return {"records": rows("SELECT id, body, rev, by FROM node"), "ends": rows("SELECT node, reason FROM node_end"),
                "links": rows("SELECT src, dst, kind, until, by FROM link"),
                "facts": rows("SELECT node, body - 'lid' - 'at' - 'until' - 'fact' - 'pair' - 'undoes' - 'prev', source, by FROM fact"),
                "in force": rows("SELECT scope, name, setup, version FROM landed"), "kinds": rows("SELECT scope, kname, setup, mode FROM landed_kind"),
                "names": rows("SELECT space, key, own, node, how FROM node_key")}


A, B = Brain("take_back_history", True), Brain("take_back_rows", False)
C.add("one brain reads the history, the other the rows",
      (A.w.run_owner(A.op, "SELECT core_pkg_rows()")[0][0], B.w.run_owner(B.op, "SELECT core_pkg_rows()")[0][0]) in ((False, True),))


def release(b, pkg, v, pages, tool=True, mode="warn", holder=None, extra=(), box=True):
    low = pkg.lower(); s = "setup:%s/%d" % (low, v); seen = [{"kind": "see", "holder": ALL}]
    grp = str(b.w.one("SELECT core_key_id_of(%s, %s)", (b.op, "group:%s/team" % low)))
    recs = [{"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1", "owns": ["group:%s/team" % low], "holds": [grp]}, "grants": seen},
            {"key": "kind:%s/memo" % low, "body": {"kind": "Kind", "name": "Memo" + pkg, "shape": "Kind/2", "mode": mode, "fields": {"line": {}}},
             "links": [{"kind": "in", "dst_key": s}], "grants": seen},
            {"key": "group:%s/team" % low, "body": {"kind": "Group", "name": "team"}, "grants": seen},
            {"key": "box", "space": "group:%s/team" % low, "body": {"kind": "Collection", "name": "box"}, "links": [{"kind": "in", "dst_key": s}], "grants": seen}][:4 if box else 3]
    if tool:
        recs.append({"key": "tool:%s/new" % low, "body": {"kind": "Tool", "name": "new_" + low, "description": "One more", "input": {"type": "object", "properties": {}},
                     "steps": []}, "links": [{"kind": "in", "dst_key": s}], "grants": seen})
    recs += [{"key": "page:%s/p%d" % (low, i), "body": {"kind": "Page", "name": "p%d" % i, "v": v}, "links": [{"kind": "in", "dst_key": s}],
              "grants": seen + ([{"kind": "change", "holder": holder}] if holder and i < 2 else [])} for i in pages]
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records": recs + list(extra)}]


def step(name, act):
    a, b = act(A), act(B)
    C.add("%s: the same answer" % name, a == b, (str(a)[:300], str(b)[:300]))
    sa, sb = A.state(), B.state()
    diff = {k: (sorted(set(sa[k]) - set(sb[k]))[:3], sorted(set(sb[k]) - set(sa[k]))[:3]) for k in sa if sa[k] != sb[k]}
    C.add("%s: the same records, ends, rights, filings, kinds, setups and names after it" % name, not diff, diff)
    return a, b


page = lambda b, i: str(b.w.one("SELECT core_apply_id(%s, NULL, %s)", (b.op, "page:m/p%d" % i)))
def first(b, pkg, pages, **kw):
    """the group first, then the operator in it, then what lies in the group's names (a group needs a member who may act)"""
    b.apply(release(b, pkg, 1, (), box=False))
    b.w.link(b.op, b.op, str(b.w.one("SELECT core_key_id_of(%s, %s)", (b.op, "group:%s/team" % pkg.lower()))), MEMBER)
    return b.apply(release(b, pkg, 1, pages, **kw))
step("a first version", lambda b: first(b, "M", range(6), holder=b.x))
step("another package", lambda b: first(b, "Q", range(2)))


def hands(b):
    b.w.run(b.x, "UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (page(b, 1),))
    b.w.run(b.x, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": 1}', 'plain')", (page(b, 0),))
    b.w.run(b.op, "SELECT core_key_alias(NULL, 'page:m/renamed', %s)", (page(b, 2),))
    return "done"
step("a person's edit and statement, an alias", hands)
a, _ = step("a next version: tool and two pages gone, the kind changed, the right moved", lambda b: b.apply(release(b, "M", 2, (0, 3, 4, 5), tool=False, mode="refuse", holder=b.y)))
C.add("... and it did end what it no longer names", any(c.get("change") == "gone" for c in a.get("changes", [])) if isinstance(a, dict) else False, str(a)[:300])
a, _ = step("refused: a record another package holds", lambda b: b.apply(release(b, "M", 3, (0,), extra=[{"key": "page:q/p0", "body": {"kind": "Page", "name": "q"},
                                                                                                        "links": [{"kind": "in", "dst_key": "setup:m/3"}]}])))
C.add("... it is refused, or stands in the way", isinstance(a, tuple) or bool(a.get("in_the_way")), str(a)[:300])
a, _ = step("refused: a right the operator cannot give", lambda b: b.apply(release(b, "M", 3, (0,), holder=b.w.one("SELECT core_key_id_of(%s, 'nobody')", (b.op,)))))
C.add("... it is refused", isinstance(a, tuple), str(a)[:300])
step("a version that names one page only", lambda b: b.apply(release(b, "M", 4, (0,), tool=False)))
step("the first again", lambda b: b.apply(release(b, "M", 5, range(6), holder=b.x)))


def team(b, ver, on=True, older=False, name="Team"):
    low = name.lower()
    """a package whose automation identity is a member of the package's own group, as a release makes one: the identity's member link
    and the release's members list. on False: the next version drops the identity, its automation and the membership"""
    n = [int(x) for x in ver.split(".")]; st = "setup:%s/%s" % (low, ver); rel = "%s@%s" % (name, ver); who = "@identity:automations:" + low
    ident = "automation-identity:@seed:automations:" + low; inside = [{"kind": "in", "dst_key": st}]; seen = [{"kind": "see", "holder": ALL}]
    joins = [["automation-identity:%s" % b.w.one("SELECT core_key_id_of(%s, %s)", (b.op, "automations:" + low)), "group:" + low]] if on else []
    recs = [{"key": st, "body": {"kind": "Setup", "shape": "Setup/1", "name": name, "version": n[0] * 10000 + n[1] * 100 + n[2],
                                 "owns": ["group:" + low] + ([ident] if on else [])}, "links": [], "grants": seen},
            {"key": "group:" + low, "body": {"kind": "Group", "name": name}, "links": [], "grants": []},
            {"key": "collection:%s/inbox" % low, "body": {"kind": "Collection", "name": "Inbox"}, "links": inside,
             "grants": [{"kind": "see", "holder_key": "group:" + low}] + ([{"kind": "change", "holder_key": who}] if on else [])},
            {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": name, "version": ver, "digest": rel + ("x" if older else ""), "types": [],
                                                "names": {}, "members": joins, "public": [], "contributions": [], "uses": {}}, "links": [], "grants": seen},
            {"key": "installed:" + low, "body": {"kind": "Installed", "package": name, "version": ver, "release": rel, "digest": rel}, "links": [], "grants": seen}]
    if on:
        recs += [{"key": ident, "body": {"kind": "Identity", "name": "team"}, "links": [{"kind": "member", "dst_key": "group:" + low}], "grants": []},
                 {"key": "automation:%s/file" % low, "body": {"kind": "Automation", "name": low + ".file", "run_as": who, "scope": "@seed:collection:%s/inbox" % low,
                                                         "steps": [{"action": "note"}]}, "links": inside, "grants": []}]
    return [{"package": name, "scope": "all", "version": ver, "records": recs}]


members = lambda b, low="team": sorted(J(list(r)) for r in b.w.rows("SELECT src, dst FROM link WHERE kind = 1 AND dst = core_key_id_of(%s, %s)", (b.op, "group:" + low)))
a, _ = step("a package whose identity a release puts in its group", lambda b: b.apply(team(b, "1.0.0")))
C.add("... the identity is a member of the group", len(members(A)) == 1 and members(A) == members(B), (members(A), members(B), str(a)[:300]))
a, _ = step("refused: the same version with other contents", lambda b: b.apply(team(b, "1.0.0", older=True)))
C.add("... it is refused, and the membership stays", (isinstance(a, tuple) or bool(a.get("in_the_way"))) and len(members(A)) == 1, str(a)[:300])
step("the next version drops the identity and the membership", lambda b: b.apply(team(b, "1.1.0", on=False)))
C.add("... no member is left in the group, on either", members(A) == members(B) == [], (members(A), members(B)))
a, _ = step("another such package", lambda b: b.apply(team(b, "1.0.0", name="Crew")))
C.add("... its identity is a member of its group", len(members(A, "crew")) == 1 and members(A, "crew") == members(B, "crew"), str(a)[:300])
a, _ = step("that package ends", lambda b: b.apply([{"package": "Crew", "scope": "all", "version": "1.0.0", "records": []}]))
C.add("... it went, and the membership with it, on both", isinstance(a, dict) and members(A, "crew") == members(B, "crew") == [], (members(A, "crew"), members(B, "crew"), str(a)[:300]))
C.add("the names agree with their history in both", A.w.one("SELECT core_node_key_check()") == 0 and B.w.one("SELECT core_node_key_check()") == 0)
finish("rows_take_back", C, "what a release takes back is the same from the rows as from the history")

"""Keeping one Setup for a package changes nobody's sight or rights. Two brains get the same people and the same releases; one has the
core setting one_setup on. After each step the same people see and may change the same records (by their keys), and see the same of what
the package has in force.
  1 a first version: a kind, a tool, a group it holds, a collection in the group's names, pages, a right to change two pages for x
  2 y is given sight of a page of that version, and z sight of that version's Setup itself
  3 a next version that drops the tool and two pages and gives the right to y instead
  4 a release refused for a right the operator cannot give, between two versions
  5 back to the first version's records, as a newer version
  6 the package ends, then comes back
With the setting on, the package whose Setup z may see makes a new Setup at the next version, as with it off: z's right reaches what
that Setup held and nothing it would hold later."""
import json

from lib import *

C = Checks(); J = lambda o: json.dumps(o, default=str, sort_keys=True)


class Brain:
    def __init__(self, name, on):
        self.w = w = World(name); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
        w.su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(on),))
        self.op = w.person(9991, J({"kind": "Person", "name": "operator"}))
        w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (self.op,))
        self.people = [w.person(9992 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("x", "y", "z"))]

    def apply(self, rel):
        try:
            d = self.w.run(self.op, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
            if d.get("changes"): self.w.run(self.op, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))
            return sorted(J(c) for c in d.get("changes", [])) + sorted(J(x) for x in d.get("in_the_way", []))
        except psycopg.Error as e:
            return (e.sqlstate, e.diag.constraint_name, e.diag.message_primary)

    def key(self, k): return str(self.w.one("SELECT core_key_id_of(%s, %s)", (self.op, k)))
    def give(self, who, k, kind): self.w.link(self.op, self.people[who], self.key(k), kind)

    def sight(self):
        """for each person: the keys they see and may change, but the Setups' own; and the keys of what is filed in the Setup in force
        that they see"""
        out = {}
        keys = sorted(KEYS); ids = [str(self.w.one("SELECT core_key_id_of(%s, %s)", (self.op, k))) for k in keys]
        live = {str(r[0]) for r in self.w.rows("SELECT id FROM node WHERE id = ANY (%s::uuid[])", (ids,))}
        keys, ids = [k for k, i in zip(keys, ids) if i in live], [i for i in ids if i in live]
        filed = {str(r[0]) for r in self.w.rows("""SELECT l.src FROM landed d JOIN link l ON l.dst = d.setup AND l.kind = 5 AND (l.until IS NULL OR l.until > now())
                                                    WHERE NOT EXISTS (SELECT 1 FROM node_end e WHERE e.node = l.src)""")}
        for i, p in enumerate(self.people):
            rows = self.w.run(p, "SELECT x.k, x.n::text, core_may_see(x.n), core_may_change(x.n) FROM unnest(%s::text[], %s::uuid[]) x(k, n) ORDER BY 1", (keys, ids))
            out["xyz"[i]] = {"see": [r[0] for r in rows if r[2]], "change": [r[0] for r in rows if r[3]], "in force": [r[0] for r in rows if r[2] and r[1] in filed]}
        return out


OFF, ON = Brain("one_setup_off", False), Brain("one_setup_on", True)
KEYS = set()   # every key a release sends at the operator's own names, but the Setups


def release(b, pkg, v, pages, tool=True, holder=None, box=True):
    low = pkg.lower(); s = "setup:%s/%d" % (low, v); seen = [{"kind": "see", "holder": ALL}]
    grp = str(b.w.one("SELECT core_key_id_of(%s, %s)", (b.op, "group:%s/team" % low)))
    recs = [{"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1", "owns": ["group:%s/team" % low], "holds": [grp]}, "grants": seen},
            {"key": "kind:%s/memo" % low, "body": {"kind": "Kind", "name": "Memo" + pkg, "shape": "Kind/2", "mode": "warn", "fields": {"line": {}}},
             "links": [{"kind": "in", "dst_key": s}], "grants": seen},
            {"key": "group:%s/team" % low, "body": {"kind": "Group", "name": "team"}, "grants": seen},
            {"key": "box", "space": "group:%s/team" % low, "body": {"kind": "Collection", "name": "box"}, "links": [{"kind": "in", "dst_key": s}], "grants": seen}][:4 if box else 3]
    if tool:
        recs.append({"key": "tool:%s/new" % low, "body": {"kind": "Tool", "name": "new_" + low, "description": "One more", "input": {"type": "object", "properties": {}},
                     "steps": []}, "links": [{"kind": "in", "dst_key": s}], "grants": seen})
    recs += [{"key": "page:%s/p%d" % (low, i), "body": {"kind": "Page", "name": "p%d" % i, "v": v}, "links": [{"kind": "in", "dst_key": s}],
              "grants": seen + ([{"kind": "change", "holder": holder}] if holder and i < 2 else [])} for i in pages]
    KEYS.update(r["key"] for r in recs if "space" not in r and not r["key"].startswith("setup:"))
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records": recs}]


def first(b, pkg, pages, **kw):
    """the group first, then the operator in it, then what lies in the group's names (a group needs a member who may act)"""
    b.apply(release(b, pkg, 1, (), box=False))
    b.w.link(b.op, b.op, str(b.w.one("SELECT core_key_id_of(%s, %s)", (b.op, "group:%s/team" % pkg.lower()))), MEMBER)
    return b.apply(release(b, pkg, 1, pages, **kw))


def step(name, act):
    a, b = act(OFF), act(ON)
    refused = lambda x: isinstance(x, tuple) or any('"what"' in c for c in x)
    plain = lambda x: {c for c in x if '"setup:' not in c}
    C.add("%s: refused alike, and nothing changes with it on that does not with it off" % name,
          refused(a) == refused(b) and (refused(a) or plain(b) <= plain(a)), (str(a)[:300], str(b)[:300]))
    so, sn = OFF.sight(), ON.sight()
    C.add("%s: the same people see and may change the same records" % name, so == sn,
          {p: {k: (sorted(set(so[p][k]) ^ set(sn[p][k])))[:4] for k in so[p]} for p in so})


step("a first version", lambda b: first(b, "M", range(6), holder=b.people[0]))
step("N, whose first Setup z may see", lambda b: first(b, "N", range(3)))
step("rights given on records of that version", lambda b: (b.give(1, "page:m/p3", SEE), b.give(2, "setup:n/1", SEE)))
step("the next version", lambda b: b.apply(release(b, "M", 2, range(4), tool=False, holder=b.people[1])))
step("N's next version", lambda b: b.apply(release(b, "N", 2, range(5))))
step("refused: a right the operator cannot give", lambda b: b.apply(release(b, "M", 3, (0,), holder=b.w.one("SELECT core_key_id_of(%s, 'nobody')", (b.op,)))))
step("back to the first version's records", lambda b: b.apply(release(b, "M", 3, range(6), holder=b.people[0])))
step("the package ends", lambda b: b.apply([{"package": "M", "scope": "all", "version": "3.0.0", "records": []}]))
step("and comes back", lambda b: b.apply(release(b, "M", 4, range(6), holder=b.people[0])))
setups = lambda b, low: b.w.one("SELECT count(*) FROM record_head h JOIN node n ON n.id = h.node WHERE h.kind = 'Setup' AND b2_json(n.body)->>'name' = %s", (low.upper(),))
C.add("Setups of M: 4 with the setting off, 1 with it on", (setups(OFF, "m"), setups(ON, "m")) == (4, 1), (setups(OFF, "m"), setups(ON, "m")))
C.add("Setups of N: 2 on both, for z may see the first", (setups(OFF, "n"), setups(ON, "n")) == (2, 2), (setups(OFF, "n"), setups(ON, "n")))
inforce = lambda b: b.w.rows("SELECT version, EXISTS (SELECT 1 FROM node_end e WHERE e.node = setup) FROM landed WHERE name = 'M'")
C.add("M is in force at version 4 on both, on a live Setup", inforce(OFF) == inforce(ON) == [(4, False)], (inforce(OFF), inforce(ON)))
finish("one_setup_sight", C, "one Setup for a package changes nobody's sight or rights")

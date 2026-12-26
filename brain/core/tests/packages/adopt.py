"""Apply takes a record into a manager (core/sql/packages/apply.sql, core_apply_adoptable). A record written outside apply sits
in no landed Setup, so no manager owns it, and an install that names it would be refused (409 apply_conflict, "in no setup").
Apply takes it into the manager in the same apply when all of this holds: it is at one of the manager's desired keys and no
manager owns it; the operator itself wrote it and every revision of it; its kind is the desired kind; and it belongs to the
manager: its body names the manager as its package, or, with no package field, the operator alone filed it in an unlanded Setup
of the manager's name, or it is an automation's own Identity, known by its key and its Automation. The normal diff applies over
it and facts.adopted lists it, with what others linked, wrote and filed under it, and its grants. A record filed in a Setup
landed on any scope, or in a landable Collection of another name, or itself landed, is not taken. A record in the names of a group that
the manager alone lists goes with the group, filed or not, when it sits at the group's own key and not where an alias leads, and
facts.adopted lists it by the group. A Collection filed in no Setup is known by its key, when the
manager's Setup in force lists no records of its own and no other manager has a Setup in force in that folder. Each case is one apply of one
desired record, through brain-api's own apply (core/api/records/apply.py, run), as the operator: a taken one as a dry run, some then
written with its hash; a refused one as a dry run that answers the 409. Acts go through batch.write and apply.run, as
core_app with core.caller set."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import apply as records_apply
from core.api.records import batch
from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, json, os, sys
from psycopg_pool import ConnectionPool
from lib import *

C = Checks(); J = json.dumps
DB = "core_apply_adopt"
su, app = fresh_db(DB); w = World(DB, su, app)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9961, J({"kind": "Person", "name": "operator"}))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
PX = w.person(9962, J({"kind": "Person", "name": "someone"}))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP


def write(me, ops):
    try: return batch.write(me, ops)
    except errors.Fail as e: return "%s %s" % (e.status, e.msg)


def old(key, body, edits=()):
    """a record at the operator's key, written outside apply: filed in no landed Setup; then each edit, by its writer"""
    r = write(OP, [{"op": "node", "key": key, "body": body}])
    assert not isinstance(r, str), r
    nid = r[0]["id"]
    for who, b in edits:
        rev = w.one("SELECT rev FROM node WHERE id = %s", (nid,))
        got = write(who, [{"op": "edit", "id": nid, "rev": rev, "body": J(b)}])
        assert not isinstance(got, str), got
    return nid


def apply(mgr, item, dry=True, expect=None):
    """apply.run for manager mgr with one desired record (a Setup named mgr first): its answer, or '409 <reason> <conflicts>'"""
    a = {"manager": mgr, "setup": {"key": "setup:" + mgr, "body": {"kind": "Setup", "name": mgr, "version": 1, "shape": "Setup/1"}},
         "desired": [item]}
    if expect: a["expect"] = expect
    context.AGENT.dry = dry
    try: return records_apply.run(OP, a)
    except errors.Fail as e: return "%s %s %s" % (e.status, e.extra.get("reason"), J(e.extra.get("conflicts"), default=str))
    finally: context.AGENT.dry = False


def ty(name, pkg="Delivery", v="0.1.4", kind="Type"):
    return {"kind": kind, "name": name, "package": pkg, "version": v}


# 1 adopt: the operator wrote it and both its edits, it names Delivery, a Type at a Type's key
A = old("type:Roll", J(ty("Roll", v="0.1.2")), [(OP, ty("Roll", v="0.1.3")), (OP, ty("Roll", v="0.1.4"))])
want = {"key": "type:Roll", "body": ty("Roll", v="0.2.1"), "links": [{"kind": "in", "dst_key": "setup:Delivery"}]}
d = apply("Delivery", want)
ad = (d.get("facts") or {}).get("adopted") if isinstance(d, dict) else None
C.add("1 a record of the package written outside apply, every revision the operator's: the dry run takes it (facts.adopted names it)",
      isinstance(ad, list) and len(ad) == 1 and ad[0].get("id") == A and ad[0].get("key") == "type:Roll" and ad[0].get("kind") == "Type"
      and ad[0].get("rev") == 3 and ad[0].get("by") == "package" and "setup" not in ad[0], d)
C.add("1 and the normal diff applies over it: an edit of rev 3, nothing written by the dry run",
      isinstance(d, dict) and any(o["op"] == "edit" and o["id"] == A and o["rev"] == 3 for o in d["ops"])
      and w.one("SELECT rev FROM node WHERE id = %s", (A,)) == 3, d)
g = apply("Delivery", want, dry=False, expect=d.get("plan_sha256") if isinstance(d, dict) else None)
C.add("1 written with the dry run's hash: the body is 0.2.1 and it is filed in the landed Setup of Delivery",
      isinstance(g, dict) and json.loads(w.one("SELECT body FROM node WHERE id = %s", (A,))).get("version") == "0.2.1"
      and w.one("SELECT count(*) FROM link l JOIN landed ld ON ld.setup = l.dst WHERE l.src = %s AND l.kind = 5 AND ld.name = 'Delivery'", (A,)) == 1, g)
d2 = apply("Delivery", want)
C.add("1 the next apply finds it owned, with nothing left to take (adopted empty, the same body: no op on it)",
      isinstance(d2, dict) and d2["facts"].get("adopted") == [] and not any(o.get("id") == A for o in d2["ops"]), d2)

# 2 another manager owns it (filed in a landed Setup of Other): refused
B2 = old("type:Two", J(ty("Two", pkg="Other")))
o = apply("Other", {"key": "type:Two", "body": ty("Two", pkg="Other"), "links": [{"kind": "in", "dst_key": "setup:Other"}]})
o = apply("Other", {"key": "type:Two", "body": ty("Two", pkg="Other"), "links": [{"kind": "in", "dst_key": "setup:Other"}]}, dry=False,
          expect=o.get("plan_sha256") if isinstance(o, dict) else None)
r = apply("Delivery", {"key": "type:Two", "body": ty("Two", pkg="Delivery")})
C.add("2 a record another manager owns: 409, moving between managers, nothing taken", isinstance(o, dict) and isinstance(r, str)
      and r.startswith("409 apply_conflict") and "moving between managers" in r, (o, r))

# 3 its body names another package
B3 = old("type:Three", J(ty("Three", pkg="Calls")))
r = apply("Delivery", {"key": "type:Three", "body": ty("Three")})
C.add("3 a record whose body names another package: 409, in no setup", isinstance(r, str) and r.startswith("409 apply_conflict")
      and "in no setup" in r and B3 in r, r)

# 4 one revision by someone other than the operator: refused, whatever the rest says
B4 = old("type:Four", J(ty("Four", v="0.1.0")))
write(OP, [{"op": "link", "src": PX, "dst": B4, "kind": "change"}])
r0 = apply("Delivery", {"key": "type:Four", "body": ty("Four")})
C.add("4 before: while the operator wrote every revision, the same dry run takes it", isinstance(r0, dict)
      and [x["id"] for x in r0["facts"]["adopted"]] == [B4], r0)
rev = w.one("SELECT rev FROM node WHERE id = %s", (B4,))
e = write(PX, [{"op": "edit", "id": B4, "rev": rev, "body": J(ty("Four", v="0.1.1"))}])
rev = w.one("SELECT rev FROM node WHERE id = %s", (B4,))
e2 = write(OP, [{"op": "edit", "id": B4, "rev": rev, "body": J(ty("Four", v="0.1.2"))}])
r = apply("Delivery", {"key": "type:Four", "body": ty("Four")})
C.add("4 a revision by someone else, the last one the operator's: 409, in no setup", not isinstance(e, str) and not isinstance(e2, str)
      and str(w.one("SELECT by FROM node WHERE id = %s", (B4,))) == OP and isinstance(r, str) and r.startswith("409 apply_conflict")
      and B4 in r, (e, e2, r))

# 5 the desired kind is another kind than the stored one
B5 = old("type:Five", J(ty("Five")))
r = apply("Delivery", {"key": "type:Five", "body": ty("Five", kind="Kind")})
C.add("5 a desired kind other than the stored one: 409, in no setup", isinstance(r, str) and r.startswith("409 apply_conflict")
      and B5 in r, r)

# 6-11 no package field (as on Kinds, Tools and Automations): the filing counts instead, an `in` link (kind 5) that the operator
# added to an older Setup of Delivery's own. That Setup is not landed: records filed in a landed one are owned already.
def kind(name): return {"kind": "Kind", "name": name, "shape": "Kind/2", "fields": {}}
def old_setup(key, name):
    r = write(OP, [{"op": "node", "key": key, "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1"}}])
    assert not isinstance(r, str), r
    return r[0]["id"]
def file_in(who, src, dst):
    r = write(who, [{"op": "link", "src": src, "dst": dst, "kind": "in"}]); assert not isinstance(r, str), r
OLDS = old_setup("setup:Delivery/0.1", "Delivery")
OTHER = old_setup("setup:Calls/0.1", "Calls")

K6 = old("kind:Six", J(kind("Six"))); file_in(OP, K6, OLDS)
r = apply("Delivery", {"key": "kind:Six", "body": kind("Six")})
ad = r["facts"]["adopted"] if isinstance(r, dict) else None
C.add("6 no package field, filed by the operator in Delivery's own older Setup: taken, by setup, naming that Setup",
      ad is not None and [(a["id"], a.get("by"), a.get("setup")) for a in ad] == [(K6, "setup", OLDS)], r)

K7 = old("kind:Seven", J(kind("Seven")))
write(OP, [{"op": "link", "src": PX, "dst": K7, "kind": "change"}, {"op": "link", "src": PX, "dst": OLDS, "kind": "change"}])
e = write(PX, [{"op": "link", "src": K7, "dst": OLDS, "kind": "in"}])
r = apply("Delivery", {"key": "kind:Seven", "body": kind("Seven")})
C.add("7 the 'in' added by someone else: 409, in no setup", not isinstance(e, str) and isinstance(r, str)
      and r.startswith("409 apply_conflict") and K7 in r, (e, r))

S8 = old_setup("setup:Delivery/0.0", "Delivery")
write(OP, [{"op": "link", "src": PX, "dst": S8, "kind": "change"}])
e = write(PX, [{"op": "edit", "id": S8, "rev": 1, "body": J({"kind": "Setup", "name": "Delivery", "version": 2, "shape": "Setup/1"})}])
K8 = old("kind:Eight", J(kind("Eight"))); file_in(OP, K8, S8)
r = apply("Delivery", {"key": "kind:Eight", "body": kind("Eight")})
C.add("8 its Setup edited by someone else: 409, in no setup", not isinstance(e, str) and isinstance(r, str)
      and r.startswith("409 apply_conflict") and K8 in r, (e, r))

K9 = old("kind:Nine", J(kind("Nine"))); file_in(OP, K9, OLDS); file_in(OP, K9, OTHER)
e = write(OP, [{"op": "unlink", "src": K9, "dst": OTHER, "kind": "in"}])
live = w.one("SELECT count(*) FROM link WHERE src = %s AND kind = 5", (K9,))
r = apply("Delivery", {"key": "kind:Nine", "body": kind("Nine")})
C.add("9 a removed 'in' to another package's Setup, the live one Delivery's: 409, in no setup", not isinstance(e, str) and live == 1
      and isinstance(r, str) and r.startswith("409 apply_conflict") and K9 in r, (e, live, r))

T10 = old("type:Ten", J(ty("Ten", pkg="Calls"))); file_in(OP, T10, OLDS)
r = apply("Delivery", {"key": "type:Ten", "body": ty("Ten")})
C.add("10 body.package names another package, with a live 'in' to Delivery's Setup: 409 (the Setup path is not read)",
      isinstance(r, str) and r.startswith("409 apply_conflict") and T10 in r, r)

K11 = old("kind:Eleven", J(kind("Eleven")))
r = apply("Delivery", {"key": "kind:Eleven", "body": kind("Eleven")})
C.add("11 no package field and no filing: 409 (its key says nothing)", isinstance(r, str) and r.startswith("409 apply_conflict") and K11 in r, r)

K12 = old("kind:Twelve", J(kind("Twelve"))); file_in(OP, K12, OLDS)
e = write(OP, [{"op": "unlink", "src": K12, "dst": OLDS, "kind": "in"}]); file_in(OP, K12, OLDS)
r = apply("Delivery", {"key": "kind:Twelve", "body": kind("Twelve")})
C.add("12 its 'in' to Delivery's Setup removed once and added again: 409 (an 'in' removed once counts against it)", not isinstance(e, str) and isinstance(r, str)
      and r.startswith("409 apply_conflict") and K12 in r, (e, r))


# an adopted record is an edit at the rev the diff read, even of the same body (node_edit checks that rev as it writes): K6
d6 = apply("Delivery", {"key": "kind:Six", "body": kind("Six"), "links": [{"kind": "in", "dst_key": "setup:Delivery"}]})
g6 = apply("Delivery", {"key": "kind:Six", "body": kind("Six"), "links": [{"kind": "in", "dst_key": "setup:Delivery"}]}, dry=False,
           expect=d6.get("plan_sha256") if isinstance(d6, dict) else None)
C.add("an adopted record of the same body: an edit at the rev read, written with the dry run's hash, filed in Delivery",
      isinstance(d6, dict) and any(a["id"] == K6 for a in d6["facts"]["adopted"]) and isinstance(g6, dict)
      and any(o["op"] == "edit" and o["id"] == K6 and o["rev"] == 1 for o in d6["ops"])
      and w.one("SELECT count(*) FROM link l JOIN landed ld ON ld.setup = l.dst WHERE l.src = %s AND l.kind = 5 AND ld.name = 'Delivery'", (K6,)) == 1,
      (d6, g6))

# a collection people filed into, adopted on its Setup filing: the plan reports what others linked, wrote and filed under it
CA2 = old("collection:A2", J({"kind": "Collection", "name": "A2", "shape": "Collection/1"})); file_in(OP, CA2, OLDS)
write(OP, [{"op": "link", "src": PX, "dst": CA2, "kind": "change"}])
mine = write(PX, [{"op": "node", "as": "m", "body": {"kind": "Note", "name": "mine"}}, {"op": "link", "src": "m", "dst": CA2, "kind": "in"},
                  {"op": "fact", "node": CA2, "body": {"kind": "note", "text": "hi"}, "source": "person"}])
r = apply("Delivery", {"key": "collection:A2", "body": {"kind": "Collection", "name": "A2", "shape": "Collection/1"}})
a2 = [a for a in r["facts"]["adopted"] if a["id"] == CA2] if isinstance(r, dict) else []
C.add("adopted, with linked_by_others 1, facts_by_others 1, filed_under {operator 0, others 1}, and its grants (the operator's own and someone's change)",
      not isinstance(mine, str) and len(a2) == 1
      and (a2[0].get("linked_by_others"), a2[0].get("facts_by_others"), a2[0].get("filed_under")) == (1, 1, {"operator": 0, "others": 1})
      and a2[0].get("grants") == sorted([{"holder": OP, "kind": "change", "by": OP}, {"holder": PX, "kind": "change", "by": OP}], key=lambda x: x["holder"]),
      (mine, r))

# filed_under counts the records under it through a sub-collection too (closure), split into the operator's and the rest
SUB = old("collection:A2sub", J({"kind": "Collection", "name": "A2sub", "shape": "Collection/1"})); file_in(OP, SUB, CA2)
subs = write(PX, [{"op": "node", "as": "n%d" % i, "body": {"kind": "Note", "name": "sub %d" % i}} for i in range(3)]
                 + [{"op": "link", "src": "n%d" % i, "dst": SUB, "kind": "in"} for i in range(3)])
r = apply("Delivery", {"key": "collection:A2", "body": {"kind": "Collection", "name": "A2", "shape": "Collection/1"}})
a2 = [a for a in r["facts"]["adopted"] if a["id"] == CA2] if isinstance(r, dict) else []
C.add("a sub-collection the operator filed, with three of someone's records in it: filed_under {operator 1, others 4}",
      not isinstance(subs, str) and len(a2) == 1 and a2[0].get("filed_under") == {"operator": 1, "others": 4}, (subs, r))

# the grants on the adopted record itself are listed, the operator's own included (they stay on it once it is taken)
TB = old("type:Bee", J(ty("Bee")))
g = write(OP, [{"op": "link", "src": PX, "dst": TB, "kind": "see"}])
r = apply("Delivery", {"key": "type:Bee", "body": ty("Bee")})
ab = [a for a in r["facts"]["adopted"] if a["id"] == TB] if isinstance(r, dict) else []
C.add("a see grant the operator wrote on it: adopted lists it (holder, kind, by), linked_by_others still 0",
      not isinstance(g, str) and len(ab) == 1
      and ab[0].get("grants") == [{"holder": PX, "kind": "see", "by": OP}, {"holder": OP, "kind": "change", "by": OP}]
      and ab[0].get("linked_by_others") == 0 and "grants_capped" not in ab[0], (g, r))

# filed in a Setup landed on another scope than "all": refused too
S13 = old_setup("setup:Delivery/0.2", "Delivery")
TC = old("type:Cee", J(ty("Cee"))); file_in(OP, TC, S13)
r0 = apply("Delivery", {"key": "type:Cee", "body": ty("Cee")})
KC = old("kind:Cee", J(kind("Cee"))); file_in(OP, KC, S13)
r0k = apply("Delivery", {"key": "kind:Cee", "body": kind("Cee")})
e = write(OP, [{"op": "install"}, {"op": "link", "src": OP, "dst": S13, "kind": 110}])
scoped = w.one("SELECT count(*) FROM landed WHERE setup = %s AND scope = %s", (S13, OP))
r = apply("Delivery", {"key": "type:Cee", "body": ty("Cee")})
rk = apply("Delivery", {"key": "kind:Cee", "body": kind("Cee")})
C.add("before its Setup lands it is taken; once that Setup is landed on another scope: 409, by package and by setup alike",
      isinstance(r0, dict) and any(a["id"] == TC for a in r0["facts"]["adopted"])
      and isinstance(r0k, dict) and any(a["id"] == KC for a in r0k["facts"]["adopted"]) and not isinstance(e, str) and scoped == 1
      and isinstance(r, str) and r.startswith("409 apply_conflict") and TC in r
      and isinstance(rk, str) and rk.startswith("409 apply_conflict") and KC in rk, (r0, r0k, e, scoped, r, rk))
CC = old("collection:Cee", J({"kind": "Collection", "name": "Cee", "shape": "Collection/1"})); file_in(OP, CC, S13)
TC2 = old("type:Cee2", J(ty("Cee2"))); file_in(OP, TC2, CC)
r = apply("Delivery", {"key": "type:Cee2", "body": ty("Cee2")})
C.add("filed only through a collection in that landed Setup: 409", isinstance(r, str) and r.startswith("409 apply_conflict") and TC2 in r, r)

# an "in" to a landable Collection (a name and a numeric version) of another name counts as one to another package's Setup
PLAIN = old("collection:Plain", J({"kind": "Collection", "name": "Plain", "shape": "Collection/1"}))
LAND = old("collection:Calls", J({"kind": "Collection", "name": "Calls", "version": 1, "shape": "Collection/1"}))
KD1 = old("kind:Dee1", J(kind("Dee1"))); file_in(OP, KD1, OLDS); file_in(OP, KD1, PLAIN)
KD2 = old("kind:Dee2", J(kind("Dee2"))); file_in(OP, KD2, OLDS); file_in(OP, KD2, LAND)
r1 = apply("Delivery", {"key": "kind:Dee1", "body": kind("Dee1")})
r2 = apply("Delivery", {"key": "kind:Dee2", "body": kind("Dee2")})
C.add("also in a plain Collection: taken; also in a landable Collection named Calls: 409",
      isinstance(r1, dict) and [a["id"] for a in r1["facts"]["adopted"]] == [KD1]
      and isinstance(r2, str) and r2.startswith("409 apply_conflict") and KD2 in r2, (r1, r2))

# a count cut at the limit reads ">=1000", not 1000
TE = old("type:Eee", J(ty("Eee")))
w.mk(PX, "INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('i', g), 'person' FROM generate_series(1, 1000) g", (TE,))
r = apply("Delivery", {"key": "type:Eee", "body": ty("Eee")})
ae = [a for a in r["facts"]["adopted"] if a["id"] == TE] if isinstance(r, dict) else []
C.add("1,000 facts by others: facts_by_others '>=1000'; the uncut counts stay numbers",
      len(ae) == 1 and ae[0].get("facts_by_others") == ">=1000" and ae[0].get("linked_by_others") == 0
      and ae[0].get("filed_under") == {"operator": 0, "others": 0}, r)

# a record that is itself landed (a Collection may land) is not taken
CA3 = old("collection:A3", J({"kind": "Collection", "name": "A3", "version": 1, "shape": "Collection/1"})); file_in(OP, CA3, OLDS)
r0 = apply("Delivery", {"key": "collection:A3", "body": {"kind": "Collection", "name": "A3", "version": 1, "shape": "Collection/1"}})
e = write(OP, [{"op": "install"}, {"op": "link", "src": ALL, "dst": CA3, "kind": 110}])
landed = w.one("SELECT count(*) FROM landed WHERE setup = %s", (CA3,))
r = apply("Delivery", {"key": "collection:A3", "body": {"kind": "Collection", "name": "A3", "version": 1, "shape": "Collection/1"}})
C.add("before landing it is taken; landed itself: 409", isinstance(r0, dict) and any(a["id"] == CA3 for a in r0["facts"]["adopted"])
      and landed == 1 and isinstance(r, str) and r.startswith("409") and CA3 in r, (r0, e, landed, r))

# an automation's own Identity, written outside apply and filed in no Setup: taken by its place (the operator's key
# automation-identity:<its automation>) and its use (an Automation the operator filed in the manager's landed Setup runs as it)
DEL = str(w.one("SELECT setup FROM landed WHERE scope = %s AND name = 'Delivery'", (ALL,)))
OTH = str(w.one("SELECT setup FROM landed WHERE scope = %s AND name = 'Other'", (ALL,)))
def ident(a, **more): return dict({"kind": "Identity", "name": "runs " + a[-4:], "automation": a}, **more)
def pair(n, setup=DEL, key=None, field=None, runs=True, by=OP, **more):
    """an Automation (filed in setup, by its writer) and the Identity it runs as, at its key: -> (the Automation's id, the Identity's, the desired record)"""
    a = old("automation:I%d" % n, J({"kind": "Automation", "name": "I%d" % n}))
    body = ident(field or a, **more); key = key or "automation-identity:" + (field or a); i = old(key, J(body))
    if runs:
        got = write(OP, [{"op": "edit", "id": a, "rev": 1, "body": J({"kind": "Automation", "name": "I%d" % n, "run_as": i})}]); assert not isinstance(got, str), got
    if by != OP:
        got = write(OP, [{"op": "link", "src": by, "dst": x, "kind": "change"} for x in (a, setup)]); assert not isinstance(got, str), got
    if setup: file_in(by, a, setup)
    return a, i, {"key": key, "body": body, "links": [{"kind": "in", "dst_key": "setup:Delivery"}]}
def refused(name, i, item):
    r = apply("Delivery", item); C.add("identity, %s: 409, nothing taken" % name, isinstance(r, str) and r.startswith("409 apply_conflict") and i in r, r)
def grants(i): return w.su.execute("SELECT src, dst, kind, by FROM link WHERE (src = %s OR dst = %s) AND kind <> 5 ORDER BY 1, 2, 3", (i, i)).fetchall()

a, i, item = pair(1); write(OP, [{"op": "link", "src": i, "dst": PX, "kind": "see"}]); had = grants(i)
r = apply("Delivery", item); ad = r["facts"]["adopted"] if isinstance(r, dict) else []
C.add("identity: the identity of an Automation filed in the landed Setup: taken, by automation, naming that Automation",
      [(x["id"], x.get("by"), x.get("automation")) for x in ad] == [(i, "automation", a)], r)
C.add("identity: and the plan names it among the records of the core's access kinds", isinstance(r, dict) and "a Identity record written or retired" in r["facts"]["access"]["unknown"],
      r["facts"]["access"] if isinstance(r, dict) else r)
g = apply("Delivery", item, dry=False, expect=r.get("plan_sha256") if isinstance(r, dict) else None)
C.add("identity: written: filed in the landed Setup of Delivery, and every grant from and to it as before", isinstance(g, dict) and had != [] and grants(i) == had
      and w.one("SELECT count(*) FROM link l JOIN landed ld ON ld.setup = l.dst WHERE l.src = %s AND l.kind = 5 AND ld.name = 'Delivery'", (i,)) == 1, (g, had, grants(i)))
_, i, item = pair(2, runs=False); refused("no Automation runs as it", i, item)
_, i, item = pair(3, setup=None); refused("its Automation is filed nowhere", i, item)
_, i, item = pair(4, setup=OTH); refused("its Automation is another manager's", i, item)
_, i, item = pair(5, key="identity:elsewhere"); refused("it sits at another key", i, item)
_, i, item = pair(6, package="Calls"); refused("its package field names another package", i, item)
_, i, item = pair(7, field="not-an-id"); refused("its automation field is no id", i, item)
_, i, item = pair(8, by=PX); refused("someone else filed the Automation", i, item)
a, i, item = pair(9)
write(OP, [{"op": "unlink", "src": a, "dst": DEL, "kind": "in"}]); file_in(OP, a, DEL); refused("the Automation's filing was once taken back", i, item)
_, i, item = pair(10); write(OP, [{"op": "link", "src": PX, "dst": i, "kind": "change"}])
e = write(PX, [{"op": "edit", "id": i, "rev": 1, "body": J(item["body"])}]); assert not isinstance(e, str), e
refused("someone else wrote a revision of it", i, item)
a, i, item = pair(11); write(OP, [{"op": "link", "src": PX, "dst": a, "kind": "change"}])
e = write(PX, [{"op": "edit", "id": a, "rev": 2, "body": J({"kind": "Automation", "name": "I11", "run_as": i, "more": 1})}]); assert not isinstance(e, str), e
refused("someone else wrote a revision of the Automation", i, item)

a, i, item = pair(12)
C.add("identity: before: while its Automation runs, the identity is taken", isinstance(apply("Delivery", item), dict), "")
e = write(OP, [{"op": "end", "id": a}]); assert not isinstance(e, str), e
refused("its Automation has ended", i, item)

# a record in the names of a group: it goes with the group when this manager alone lists it, though it is filed nowhere
GB = write(OP, [{"op": "node", "key": "books:group", "body": {"kind": "Group", "name": "Books"}}])[0]["id"]
write(OP, [{"op": "link", "src": OP, "dst": GB, "kind": "member"}])
def lists_group(mgr, key):                             # a Setup of mgr that lists the group, landed on "all"
    s = write(OP, [{"op": "node", "key": key, "body": {"kind": "Setup", "name": mgr, "version": 1, "shape": "Setup/1", "owns": ["books:group"]}}])[0]["id"]
    return write(OP, [{"op": "install"}, {"op": "link", "src": ALL, "dst": s, "kind": 110}])
def in_group(key, body=None):
    return write(OP, [{"op": "node", "key": key, "space": GB, "body": body or {"kind": "Collection", "name": "accounts", "shape": "Collection/1"}}])[0]["id"]
def books(key, body=None):                             # what a release of Books asks of it
    a = {"manager": "Books", "setup": {"key": "setup:Books", "body": {"kind": "Setup", "name": "Books", "version": 1, "shape": "Setup/1", "owns": ["books:group"]}},
         "desired": [{"key": key, "space": GB, "body": body or {"kind": "Collection", "name": "accounts", "shape": "Collection/1"}}]}
    context.AGENT.dry = True
    try: return records_apply.run(OP, a)
    except errors.Fail as e: return "%s %s %s" % (e.status, e.extra.get("reason"), J(e.extra.get("conflicts"), default=str))
    finally: context.AGENT.dry = False
said_no = lambda r, i: isinstance(r, str) and r.startswith("409 apply_conflict") and "in no setup" in r and i in r
ACC = in_group("books:accounts")
r0 = books("books:accounts")
C.add("group: before any Setup in force lists the group: 409, in no setup", said_no(r0, ACC), r0)
e = lists_group("Books", "setup:Books")
held = lambda: w.su.execute("SELECT src, dst, kind, by, until FROM link WHERE src = %s OR dst = %s ORDER BY 1, 2, 3", (ACC, ACC)).fetchall()
had = held(); r = books("books:accounts")
C.add("group: listed by Books alone: taken, the same body is no op, and no right on it moves", not isinstance(e, str) and isinstance(r, dict)
      and not any(o.get("id") == ACC for o in r["ops"]) and held() == had != [], (e, r))
C.add("group: facts.adopted lists it, by the group", isinstance(r, dict)
      and [(a["id"], a["by"], a.get("group")) for a in r["facts"]["adopted"]] == [(ACC, "group", GB)], r)
# a key of the group's names that an alias turns to a record outside them: the alias does not make it the group's
OUT = old("books:outside", J({"kind": "Collection", "name": "outside", "shape": "Collection/1"}))
al = write(OP, [{"op": "alias", "key": "books:aliased", "space": GB, "node": OUT}])
r = books("books:aliased", {"kind": "Collection", "name": "outside", "shape": "Collection/1"})
C.add("group: a key of its names that an alias turns to a record outside them: 409, in no setup", not isinstance(al, str) and said_no(r, OUT), (al, r))
r = books("books:accounts", {"kind": "Collection", "name": "accounts of 2027", "shape": "Collection/1"})
C.add("group: another body is one edit at the revision read", isinstance(r, dict) and [(o["op"], o["rev"]) for o in r["ops"] if o.get("id") == ACC] == [("edit", 1)], r)
r = books("books:accounts", {"kind": "Page", "text": "accounts"}); C.add("group: a desired kind other than the stored one: 409", said_no(r, ACC), r)
o = in_group("books:theirs", {"kind": "Collection", "name": "theirs", "package": "Other"}); r = books("books:theirs", {"kind": "Collection", "name": "theirs"})
C.add("group: its body names another package: 409", said_no(r, o), r)
r = books("books:other"); C.add("group: a later release that no longer names it leaves it: nothing retires it", isinstance(r, dict) and not any(o.get("id") == ACC for o in r["ops"]), r)
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
w.must(PX, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (PX, J({"consent": "member", "group": GB, "until": until})))
w.run(OP, "SELECT core_member_add(%s, %s)", (PX, GB))
own = write(PX, [{"op": "node", "key": "books:mine", "space": GB, "body": {"kind": "Collection", "name": "mine"}}])
r = books("books:mine", {"kind": "Collection", "name": "mine"}) if not isinstance(own, str) else own
C.add("group: a person's own record in the group's names: 409", not isinstance(own, str) and isinstance(r, str) and r.startswith("409") and own[0]["id"] in r, (own, r))
ED = in_group("books:edited"); before = books("books:edited")
ed = write(PX, [{"op": "edit", "id": ED, "rev": 1, "body": J({"kind": "Collection", "name": "edited by a member"})}]); r = books("books:edited")
C.add("group: somebody else wrote a revision: taken before, 409 after", isinstance(before, dict) and not isinstance(ed, str) and said_no(r, ED), (before, ed, r))
e = lists_group("Second", "setup:Second"); r = books("books:accounts")
C.add("group: a second package in force lists the group too: 409, and nothing of it is taken", not isinstance(e, str) and isinstance(r, str) and r.startswith("409") and ACC in r, (e, r))

# a Collection in no Setup, at the operator's key under the folder of the package whose Setup in force lists no records of its own
def in_force(mgr, key, who=ALL, **more):               # a Setup of mgr at that key, landed
    s = write(OP, [{"op": "node", "key": key, "body": dict({"kind": "Setup", "name": mgr, "version": 1, "shape": "Setup/1"}, **more)}])[0]["id"]
    r = write(OP, [{"op": "install"}, {"op": "link", "src": who, "dst": s, "kind": 110}]); assert not isinstance(r, str), r
    return s
def release(mgr, folder, key, body, dry=True, expect=None, version="2"):   # what mgr's next release asks: its Setup lists the record
    a = {"manager": mgr, "setup": {"key": "setup:%s/%s" % (folder, version), "body": {"kind": "Setup", "name": mgr, "version": 2, "shape": "Setup/1", "owns": [key]}},
         "desired": [{"key": key, "body": body}]}
    if expect: a["expect"] = expect
    context.AGENT.dry = dry
    try: return records_apply.run(OP, a)
    except errors.Fail as e: return "%s %s %s" % (e.status, e.extra.get("reason"), J(e.extra.get("conflicts"), default=str))
    finally: context.AGENT.dry = False
def rights(*ids): return w.su.execute("SELECT src, dst, kind, by, until FROM link WHERE dst = ANY (%s::uuid[]) AND kind IN (2, 3) ORDER BY 1, 2, 3", (list(ids),)).fetchall()
def sees(who, x): return len(w.run(who, "SELECT 1 FROM node WHERE id = %s", (x,)))
coll = lambda name, **more: dict({"kind": "Collection", "name": name}, **more)
FORCE = in_force("Pantry", "setup:pantry/1")
SHELF = old("collection:pantry/shelf", J(coll("shelf"))); JAR = old("jar", J({"kind": "Note", "text": "private"})); file_in(OP, JAR, SHELF)
had = rights(SHELF, JAR); hidden = (sees(PX, SHELF), sees(PX, JAR))
r = release("Pantry", "pantry", "collection:pantry/shelf", coll("shelf"))
C.add("key: the operator's collection under the folder of the package's Setup in force: taken, by its key, naming that Setup",
      isinstance(r, dict) and [(a["id"], a["by"], a.get("setup")) for a in r["facts"]["adopted"]] == [(SHELF, "key", FORCE)], r)
g = release("Pantry", "pantry", "collection:pantry/shelf", coll("shelf"), dry=False, expect=r.get("plan_sha256") if isinstance(r, dict) else None)
C.add("key: written: no right on it or on what is filed in it moved, and who saw neither sees neither", isinstance(g, dict) and had != [] and rights(SHELF, JAR) == had
      and hidden == (0, 0) == (sees(PX, SHELF), sees(PX, JAR)) and sees(OP, JAR) == 1, (g, had, rights(SHELF, JAR)))
r = release("Pantry", "pantry", "collection:pantry/shelf", coll("shelf"))
C.add("key: the same release again: nothing to take and nothing to write", isinstance(r, dict) and r["facts"]["adopted"] == [] and r["ops"] == [], r)
late = old("collection:pantry/late", J(coll("late"))); r = release("Pantry", "pantry", "collection:pantry/late", coll("late"), version="3")
C.add("key: once the Setup in force lists its records, another one is not taken by its key: 409", said_no(r, late), r)

in_force("Cellar", "setup:cellar/1")
def not_taken(why, key, body, desired=None, edits=(), mgr="Cellar", folder="cellar"):
    x = old(key, J(body), edits); r = release(mgr, folder, key, desired or body); C.add("key, %s: 409, nothing taken" % why, said_no(r, x), r); return x
not_taken("another package's folder", "collection:attic/box", coll("box"))
not_taken("a folder that only begins the same", "collection:cellar2/box", coll("box"))
not_taken("no folder in the key", "collection:cellar", coll("box"))
not_taken("a folder further in", "collection:x/cellar/box", coll("box"))
not_taken("another word before the folder", "shelf:cellar/box", coll("box"))
not_taken("a Group", "group:cellar/people", {"kind": "Group", "name": "people"})
not_taken("a Group at a collection's key", "collection:cellar/people", {"kind": "Group", "name": "people"})
not_taken("a record of another kind", "collection:cellar/page", {"kind": "Page", "text": "x"})
not_taken("its body names another package", "collection:cellar/theirs", coll("theirs", package="Attic"), coll("theirs"))
x = old("collection:cellar/edited", J(coll("edited"))); before = release("Cellar", "cellar", "collection:cellar/edited", coll("edited"))
write(OP, [{"op": "link", "src": PX, "dst": x, "kind": "change"}]); e = write(PX, [{"op": "edit", "id": x, "rev": 1, "body": J(coll("edited", more=1))}])
r = release("Cellar", "cellar", "collection:cellar/edited", coll("edited"))
C.add("key: somebody else wrote a revision: taken before, 409 after", isinstance(before, dict) and not isinstance(e, str) and said_no(r, x), (before, e, r))
x = old("collection:cellar/filed", J(coll("filed"))); file_in(OP, x, OTHER); r = release("Cellar", "cellar", "collection:cellar/filed", coll("filed"))
C.add("key: filed with another package: 409", said_no(r, x), r)
write(OP, [{"op": "unlink", "src": x, "dst": OTHER, "kind": "in"}]); r = release("Cellar", "cellar", "collection:cellar/filed", coll("filed"))
C.add("key: once filed with another package, though no more: 409", said_no(r, x), r)
theirs = write(PX, [{"op": "node", "key": "collection:cellar/own", "body": coll("own")}])[0]["id"]
write(OP, [{"op": "alias", "key": "collection:cellar/own", "node": old("collection:elsewhere", J(coll("own")))}]); r = release("Cellar", "cellar", "collection:cellar/own", coll("own"))
C.add("key: an alias leads there from another key: 409", isinstance(r, str) and r.startswith("409") and theirs not in r, r)
for n, (why, key) in enumerate((("the Setup in force sits at a key with no folder", "setup:Loft"), ("the Setup in force sits at another word's key", "record:loft/1"))):
    in_force("Loft%d" % n, key); not_taken(why, "collection:loft/%d" % n, coll("x"), mgr="Loft%d" % n, folder="loft")
not_taken("no Setup of the package in force", "collection:barn/box", coll("box"), mgr="Barn", folder="barn")
in_force("Shed", "setup:shed/1", who=OP); not_taken("its Setup landed for one person only", "collection:shed/box", coll("box"), mgr="Shed", folder="shed")
in_force("Dock", "setup:dock/1", owns=[]); not_taken("its Setup in force says it owns nothing", "collection:dock/box", coll("box"), mgr="Dock", folder="dock")
DEN = old("collection:den/box", J(coll("box"))); in_force("Den", "setup:den/1"); r = release("Den", "den", "collection:den/box", coll("box"), version="9")
C.add("key: one package in the folder: taken", isinstance(r, dict) and [a["id"] for a in r["facts"]["adopted"]] == [DEN], r)
in_force("Lair", "setup:den/2"); r = [release(m, "den", "collection:den/box", coll("box"), version=v) for m, v in (("Den", "9"), ("Lair", "10"))]
C.add("key: two packages have a Setup in force in the folder: neither takes it: 409", all(said_no(x, DEN) for x in r), r)
# a package renamed while its Setup under the old name stays in force: the folder is held by both, and the refusal names the old one
HUT = old("collection:hut/box", J(coll("box"))); was = in_force("Hut", "setup:hut/1"); in_force("Cabin", "setup:hut/2")
r = release("Cabin", "hut", "collection:hut/box", coll("box"), version="3"); no = json.loads(r.split(" ", 2)[2]) if said_no(r, HUT) else r
C.add("key: renamed, the old Setup in force: 409, and it names that Setup", isinstance(no, list) and [x.get("folder_held_by") for x in no] == [[{"name": "Hut", "setup": was}]], r)
e = write(OP, [{"op": "end", "id": was, "reason": "renamed"}]); r = release("Cabin", "hut", "collection:hut/box", coll("box"), version="3")
C.add("key: the old Setup ended: taken under the new name", not isinstance(e, str) and isinstance(r, dict) and [a["id"] for a in r["facts"]["adopted"]] == [HUT], (e, r))

# last (once a person is a member of the operator's group, only members count): a member of that group who is not the operator itself wrote a revision: refused (only core_operator() counts)
PM = w.person(9963, J({"kind": "Person", "name": "a member"}))
G = str(w.one("SELECT core_operator_group()"))
if not w.one("SELECT count(*) FROM node WHERE id = %s", (G,)):
    assert not isinstance(write(OP, [{"op": "node", "key": "operator:group", "body": {"kind": "Group", "name": "operators"}}]), str)
w.must(OP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (OP, J({"consent": "member", "group": G, "until": until})))
w.run(OP, "SELECT core_member_add(%s, %s)", (OP, G))        # the root a member first: once a person is one, only members count
e0 = w.must(PM, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (PM, J({"consent": "member", "group": G, "until": until})))
e = w.run(OP, "SELECT core_member_add(%s, %s)", (PM, G))
member = w.run(PM, "SELECT core_operator_member(%s)", (PM,))[0][0]
TA1 = old("type:A1", J(ty("A1", v="0.1.0")))
write(OP, [{"op": "link", "src": PM, "dst": TA1, "kind": "change"}])
e2 = write(PM, [{"op": "edit", "id": TA1, "rev": 1, "body": J(ty("A1", v="0.1.1"))}])
r = apply("Delivery", {"key": "type:A1", "body": ty("A1")})
C.add("a revision by an operator-group member who is not the operator: 409, in no setup", member is True
      and not isinstance(e2, str) and isinstance(r, str) and r.startswith("409 apply_conflict") and TA1 in r, (e0, e, member, e2, r))

su.close(); app.close()
finish("adopt", C, "apply takes a pre-apply record into its manager only when its package, its kind and every writer say so", {},
       "core_app through batch.write and apply.run, core.caller set")

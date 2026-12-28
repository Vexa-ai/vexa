"""sight that follows a Grant (the connections), offline: a Grant's holder sees what it is a Grant on, while it is live.
The record is the operator's keyed connection:<name>; the writes are the core's own link and fact ops, as the operator; only links that name a Grant are renewed or removed; a share by hand
is never touched; nobody else gets sight; a rerun writes nothing; an ended Grant's sight is the database's to end (access/sight.sql).
  python3 core/api/<this file>"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import grant_sight
from core.api.connections import grants
from core.api.records import keys
from core.tests import client
from core.tests.api.stand_in import stand_in
import contextlib, datetime, json, os, re, sys, time

C = client.Checks()
OPR, AUT = keys.fid(1), keys.fid(3)
P1, P2 = keys.fid(11), keys.fid(12)
keys.OPERATOR = OPR


def iso(dt): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(dt))


NOW = time.time()
LATER, LATEST, PAST = iso(NOW + 30 * 86400), iso(NOW + 60 * 86400), iso(NOW - 86400)
TGT = keys.sid("connection:svc")      # the record a connection named N declares: the operator's key connection:N


class DB:
    def __init__(s): s.nodes, s.links, s.via, s.facts, s.ran, s.writes = {}, {}, {}, [], [], []


class Cur:
    def __init__(s, db): s.db, s.r = db, []
    def fetchone(s): return s.r[0] if s.r else None
    def fetchall(s): return s.r
    def execute(s, sql, p=()):
        d, q = s.db, re.sub(r"\s+", " ", sql).strip(); d.ran.append(q.split(" ")[0])
        if q.startswith("SELECT by, body, core_ended_at"):
            n = d.nodes.get(p[0]); s.r = [(n[0], json.dumps(n[1]), n[2])] if n else []
        elif q.startswith("SELECT 1 FROM fact WHERE node = %s AND body->>'kind' = 'grant'"):
            s.r = [(1,)] if any(f[0] == p[0] and f[1].get("kind") == "grant" and f[1].get("state") in ("revoked", "expired") for f in d.facts) else []
        elif q.startswith("SELECT body FROM node"):
            n = d.nodes.get(p[0]); s.r = [(json.dumps(n[1]),)] if n and not n[2] else []
        elif q.startswith("SELECT until, via FROM link"):
            k = (p[0], p[1], 2); u = d.links.get(k)
            s.r = [(datetime.datetime.fromisoformat(u.replace("Z", "+00:00")) if u else None, d.via.get(k))] if k in d.links else []
        else: raise AssertionError("unexpected statement: " + q)
        return s


class FakeServer:
    seedkeys = keys
    DB = DB()
    @staticmethod
    @contextlib.contextmanager
    def tx(caller):
        assert caller == OPR, "read as the operator"
        yield Cur(FakeServer.DB)
    DECL = {"grant.first": {"connection": "svc", "automation": AUT, "days": 30}}
    @staticmethod
    def declared(): return FakeServer.DECL
    @staticmethod
    def write(caller, ops):
        """the core's own writes"""
        d = FakeServer.DB; d.writes.append((caller, ops))
        for o in ops:
            k = (o.get("src"), o.get("dst"), 2)
            if o["op"] == "link": assert k not in d.links; d.links[k] = o.get("until"); d.via[k] = o.get("via")
            elif o["op"] == "unlink": del d.links[k]; d.via.pop(k, None)
            elif o["op"] == "fact": d.facts.append((o["node"], o["body"], o["source"]))
        return [{"ok": True}]


stand_in(FakeServer)
calls._operator = lambda: OPR


def group(p): return keys.key_id(p, "account-group:" + p)
def gid(p): return keys.key_id(p, "grant:svc:%s" % AUT)
def grant(p, exp=LATER, by=None, ended=None):
    FakeServer.DB.nodes[gid(p)] = (by or p, {"kind": "Grant", "connection": "svc", "person": p, "automation": AUT, "expires": exp}, ended)
def reset():
    FakeServer.DB = DB()
    FakeServer.DB.nodes[TGT] = (OPR, {"kind": "Thing", "name": "svc"}, None)
def gs(p): return grant_sight.grant_sight(p, "svc", AUT)
def links(): return dict(FakeServer.DB.links)
def via(p): return FakeServer.DB.via.get((group(p), TGT, 2))


reset(); grant(P1)
ops = gs(P1)
C.add("Grant made: one see link from the holder's own group onto the record keyed connection:<its connection>, until its expiry",
      links() == {(group(P1), TGT, 2): LATER}, links())
C.add("through the core's own link write, as the operator, and no fact",
      len(FakeServer.DB.writes) == 1 and FakeServer.DB.writes[0][0] == OPR and [o["op"] for o in ops] == ["link"] and not FakeServer.DB.facts)
C.add("the link names the Grant it is given through (via)", via(P1) == gid(P1), via(P1))
C.add("no raw link statement: every change went through the core's write", not [x for x in FakeServer.DB.ran if x in ("INSERT", "UPDATE", "DELETE")])
gs(P1)
C.add("rerun: nothing written", len(FakeServer.DB.writes) == 1)
grant(P1, exp=LATEST); gs(P1)
C.add("Grant renewed: its link renewed to the new expiry, naming the Grant", links() == {(group(P1), TGT, 2): LATEST} and via(P1) == gid(P1), links())
grant(P1, ended="2026-12-13"); gs(P1)
C.add("Grant ended, then written again: its link removed", links() == {}, links())

reset(); grant(P1); FakeServer.DB.facts.append((gid(P1), {"kind": "grant", "state": "revoked"}, "broker")); gs(P1)
C.add("a revoked Grant: no sight", links() == {})
reset(); grant(P1, by=P2); gs(P1)
C.add("a Grant at the key not written by its person: no sight", links() == {})
reset(); grant(P1, exp=PAST); gs(P1)
C.add("an expired Grant: no sight (and a live link's until ends it by the walls)", links() == {})
reset(); FakeServer.DB.nodes[TGT] = (OPR, {"kind": "Person"}, None); grant(P1); gs(P1)
C.add("a Person at the key is not a target", links() == {})
reset(); del FakeServer.DB.nodes[TGT]; grant(P1); gs(P1)
C.add("no record at connection:<name>: nothing (a copy at another id is not it)", links() == {})

reset(); grant(P1)
FakeServer.DB.links[(group(P1), TGT, 2)] = PAST                       # a share by hand, with an until, before this code
gs(P1)
C.add("a hand share (no mark), even with an until: not renewed", links() == {(group(P1), TGT, 2): PAST} and not FakeServer.DB.writes)
grant(P1, ended="2026-12-13"); gs(P1)
C.add("a hand share: not removed when the Grant ends", links() == {(group(P1), TGT, 2): PAST})

reset(); grant(P1)
FakeServer.DB.links[(group(P1), TGT, 2)] = None                       # an UNMARKED hand share, no until, already there
gs(P1)
C.add("a hand share already there: the add leaves it alone and does NOT mark it", links() == {(group(P1), TGT, 2): None} and via(P1) is None and not FakeServer.DB.writes)
grant(P1, ended="2026-12-13"); gs(P1)
C.add("then the Grant is over: the unmarked hand share stays (the write does not unlink it)", links() == {(group(P1), TGT, 2): None} and not FakeServer.DB.writes)

reset(); grant(P1); grant(P2); gs(P1)
C.add("nobody else gets sight: P2 holds a Grant but no write for P2 ran, and no other group is linked",
      set(links()) == {(group(P1), TGT, 2)})

reset(); grant(P1)
_w = FakeServer.write
def refused(caller, ops): raise PermissionError("refused")
FakeServer.write = staticmethod(refused)
C.add("the write refused: no link, and the caller is not refused (None)", gs(P1) is None and links() == {})
FakeServer.write = _w
C.add("one named constant for the key prefix", grant_sight.CONNECTION_KEY == "connection:")
# an expiry is read as UTC, whatever the process's own zone, summer time included
_tz = os.environ.get("TZ")
os.environ["TZ"] = "Europe/Berlin"; time.tzset()
C.add("an expiry in summer, in a zone with summer time, is its UTC second", grant_sight.clock.epoch("2026-07-01T12:00:00Z") == 1782907200)
C.add("an expiry in winter, in a zone with summer time, is its UTC second", grant_sight.clock.epoch("2026-01-01T12:00:00Z") == 1767268800)
if _tz is None: del os.environ["TZ"]
else: os.environ["TZ"] = _tz
time.tzset()
C.done("grant_sight")

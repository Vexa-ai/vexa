"""sight that follows a Grant (the connections), offline: a Grant's holder sees what it is a Grant on, while it is live.
The record is the operator's keyed connection:<name>; the writes are the core's own link and fact ops, as the operator; only links this code marked are renewed or removed; a share by hand
is never touched; nobody else gets sight; a rerun writes nothing; the net is one statement.
  python3 core/api/<this file>"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import grants
from core.api.records import keys
from core.tests import client
from core.tests.api.stand_in import stand_in
import contextlib, json, os, re, sys, time

C = client.Checks()
OPR, AUT = keys.fid(1), keys.fid(3)
P1, P2 = keys.fid(11), keys.fid(12)
keys.OPERATOR = OPR


def iso(dt): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(dt))


NOW = time.time()
LATER, LATEST, PAST = iso(NOW + 30 * 86400), iso(NOW + 60 * 86400), iso(NOW - 86400)
TGT = keys.sid("connection:svc")      # the record a connection named N declares: the operator's key connection:N


class DB:
    def __init__(s): s.nodes, s.links, s.facts, s.ran, s.writes = {}, {}, [], [], []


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
        elif q.startswith("SELECT body FROM fact WHERE node = %s AND body->>'kind' = %s AND source = %s AND body->>'group'"):   # sight-kind: by body kind too
            m = [f for f in d.facts if f[0] == p[0] and f[1].get("kind") == p[1] and f[2] == p[2] and f[1].get("group") == p[3]]
            s.r = [(json.dumps(m[-1][1]),)] if m else []
        elif q.startswith("SELECT core_sight_mark_now"):   # the newest mark on the record for the group, as the core gives it from the facts
            m = [f for f in d.facts if f[0] == p[0] and f[1].get("kind") == "grant-sight" and f[2] == "grant-sight" and f[1].get("group") == p[1]]
            s.r = [(json.dumps(m[-1][1]) if m else None,)]
        elif q.startswith("SELECT 1 FROM link"):
            s.r = [(1,)] if (p[0], p[1], 2) in d.links else []
        elif q.startswith("SELECT l.dst::text"):
            assert isinstance(p[1], list) and p[0] == "grant-sight", "the net reads the see links on ANY(ids), then core_sight_gone per link"
            last = {}
            for f in d.facts:
                if f[0] in p[1] and f[2] == p[0] and f[1].get("kind") == p[0]: last[(f[0], f[1].get("group"))] = f[1]
            s.r = []
            for (t, g), b in last.items():
                ended = (d.nodes.get(b.get("grant")) or (0, 0, None))[2] or any(f[0] == b.get("grant") and f[1].get("state") in ("revoked", "expired") for f in d.facts)
                if (g, t, 2) in d.links and "dropped" not in b and ended: s.r.append((t, g, b.get("grant")))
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
            if o["op"] == "link": assert (o["src"], o["dst"], 2) not in d.links; d.links[(o["src"], o["dst"], 2)] = o.get("until")
            elif o["op"] == "unlink": del d.links[(o["src"], o["dst"], 2)]
            elif o["op"] == "fact": d.facts.append((o["node"], o["body"], o["source"]))
        return [{"ok": True}]


stand_in(FakeServer)
calls._operator = lambda: OPR


def group(p): return keys.key_id(p, "account-group:" + p)
def gid(p): return keys.key_id(p, "grant:svc:%s" % AUT)
def grant(p, exp=LATER, by=None, ended=None):
    FakeServer.DB.nodes[gid(p)] = (by or p, {"kind": "Grant", "connection": "svc", "person": p, "automation": AUT, "expires": exp}, ended)
def reset():
    FakeServer.DB = DB(); grants.NEXT_SIGHT[0] = 0.0
    FakeServer.DB.nodes[TGT] = (OPR, {"kind": "Thing", "name": "svc"}, None)
def gs(p): return grants.grant_sight(p, "svc", AUT)
def links(): return dict(FakeServer.DB.links)
def marks(): return [f[1] for f in FakeServer.DB.facts if f[2] == "grant-sight"]


reset(); grant(P1)
ops = gs(P1)
C.add("Grant made: one see link from the holder's own group onto the record keyed connection:<its connection>, until its expiry",
      links() == {(group(P1), TGT, 2): LATER}, links())
C.add("through the core's own link and fact writes, as the operator",
      len(FakeServer.DB.writes) == 1 and FakeServer.DB.writes[0][0] == OPR and [o["op"] for o in ops] == ["link", "fact"])
C.add("marked: a grant-sight fact on the record names the group, the Grant and the until",
      marks() == [{"kind": "grant-sight", "group": group(P1), "grant": gid(P1), "until": LATER}], marks())
C.add("no raw link statement: every change went through the core's write", not [x for x in FakeServer.DB.ran if x in ("INSERT", "UPDATE", "DELETE")])
gs(P1)
C.add("rerun: nothing written", len(FakeServer.DB.writes) == 1)
grant(P1, exp=LATEST); gs(P1)
C.add("Grant renewed: its link renewed to the new expiry, marked again", links() == {(group(P1), TGT, 2): LATEST} and marks()[-1]["until"] == LATEST, (links(), marks()))
grant(P1, ended="2026-12-13"); gs(P1)
C.add("Grant ended, then written again: its link removed, the mark says dropped", links() == {} and marks()[-1].get("dropped") is True, (links(), marks()))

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
C.add("a hand share already there: the add leaves it alone and does NOT mark it", links() == {(group(P1), TGT, 2): None} and not marks() and not FakeServer.DB.writes)
grant(P1, ended="2026-12-13"); gs(P1); grants.sight_net()
C.add("then the Grant is over: the unmarked hand share stays (neither the write nor the net unlinks it)", links() == {(group(P1), TGT, 2): None} and not FakeServer.DB.writes)

reset(); grant(P1); grant(P2); gs(P1)
C.add("nobody else gets sight: P2 holds a Grant but no write for P2 ran, and no other group is linked",
      set(links()) == {(group(P1), TGT, 2)})

reset(); grant(P1); grant(P2); gs(P1); gs(P2)
FakeServer.DB.nodes[gid(P1)] = FakeServer.DB.nodes[gid(P1)][:2] + ("2026-12-13",)     # ended outside any Grant write
n0 = len(FakeServer.DB.ran)
r = grants.sight_net()
C.add("the net: ONE statement finds the marked link whose Grant ended; only it is removed",
      FakeServer.DB.ran[n0:] == ["SELECT"] and links() == {(group(P2), TGT, 2): LATER} and r["dropped"] == 1, (FakeServer.DB.ran[n0:], links(), r))
C.add("the net: at most once in SIGHT_S", grants.sight_net() is None)
reset(); grant(P1); gs(P1); FakeServer.DB.links[(group(P2), TGT, 2)] = LATER
FakeServer.DB.nodes[gid(P1)] = FakeServer.DB.nodes[gid(P1)][:2] + ("2026-12-13",)
d = grants.sight_net(dry=True)
C.add("the net, dry: names what it would remove, writes nothing; an unmarked link is not its", d["links"] == [(group(P1), TGT)] and (group(P1), TGT, 2) in links())

reset(); grant(P1)
_w = FakeServer.write
def refused(caller, ops): raise PermissionError("refused")
FakeServer.write = staticmethod(refused)
C.add("the write refused: no link, and the caller is not refused (None)", gs(P1) is None and links() == {})
FakeServer.write = _w
C.add("one named constant for the key prefix", grants.CONNECTION_KEY == "connection:" and grants.sight_targets() == [TGT])
_q = re.sub(r"'[^']*'", "''", grants.NET_SQL)
C.add("the net's statement closes every parenthesis it opens (the fake above does not parse SQL)",
      _q.count("(") == _q.count(")") and all(_q[:i].count("(") >= _q[:i].count(")") for i in range(len(_q) + 1)), _q)
# an expiry is read as UTC, whatever the process's own zone, summer time included
_tz = os.environ.get("TZ")
os.environ["TZ"] = "Europe/Berlin"; time.tzset()
C.add("an expiry in summer, in a zone with summer time, is its UTC second", grants._when("2026-07-01T12:00:00Z") == 1782907200)
C.add("an expiry in winter, in a zone with summer time, is its UTC second", grants._when("2026-01-01T12:00:00Z") == 1767268800)
if _tz is None: del os.environ["TZ"]
else: os.environ["TZ"] = _tz
time.tzset()
C.done("grant_sight")

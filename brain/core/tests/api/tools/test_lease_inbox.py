"""Step 56, offline: no database, no server.
  python3 core/tests/api/tools/test_lease_inbox.py
It checks:
  * run_declared: a tool with lease: "take" leases the record its first step edited at the rev it left and answers {job, rev};
    lease: "end" ends it; opens: "<field>" opens the node that field names, and nothing when the caller may not see it; a dry run
    changes neither; a tool with a lease needs a session;
  * inbox: the caller's roles (person:<id> plus the header's valid roles), "$roles" read into the declared where, a declaration
    that cannot be read skipped, the block on the reply's _meta and as one text item, nothing waiting adds nothing, a failing read
    never fails the reply, and a second call within TTL_S reads nothing again;
  * new since the last reply: each item marked new or not for this caller, only new items listed in the text (all still
    counted), a changed rev or an item that left and came back new again, the cursor the same while nothing due changes;
  * R2 (off the reply path): session:local_<id> is a role (a real 42-character id), a reply never waits on a slow read past
    FIRST_WAIT_S, a stale block is served at once and refreshed in the background, and the cache and the background read both
    carry the request's task bound.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import live_sessions
from core.api.tools import call
from core.api.tools import inbox
from core.api.tools import input_keys
from core.api.tools import session
from core.tests import client
from core.tests.api.stand_in import stand_in
import json, os, sys, threading, time
ROOT = BRAIN

C = client.Checks()


class Fail(Exception):
    def __init__(self, status, msg="", **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


class FakeReads:
    asked = []
    answer = {"results": []}
    refuse = False

    @classmethod
    def find(cls, me, q):
        cls.asked.append((me, q))
        if cls.refuse:
            raise Fail(400, "no")
        return cls.answer


class FakeServer:
    Fail = Fail
    AGENT = threading.local()
    reads = FakeReads
    decl = {}
    seen = {"about-1"}

    @classmethod
    def declared(cls): return cls.decl

    @classmethod
    def may_see(cls, me, node): return node in cls.seen


stand_in(FakeServer)
FakeServer.AGENT.rid, FakeServer.AGENT.dry = None, False

# ── run_declared: lease and opens "<field>" ──────────────────────────────────────────────────────────────────────────────
did = []
session.lease_in_session = lambda me, s, job, rev: did.append(("lease", s, job, rev))
session.open_in_session = lambda me, s, node: did.append(("open", s, node))
input_keys.field_of = lambda me, node, field: {("job-1", "about"): "about-1", ("job-2", "about"): "hidden-1"}.get((node, field))
live_sessions.session_changed = lambda s: None
call.run_writes = lambda me, name, tool, shared, args, schema, ops, offer, open_node, kinds, own=(), owned=(): {"tool": tool["id"], "results": [
    {"id": args["record"], "rev": args["rev"] + 1}, {"id": "f1"}]}

SCHEMA = {"type": "object", "properties": {"record": {"type": "string"}, "rev": {"type": "integer"}}, "required": ["record", "rev"]}
MOVE = [{"op": "edit", "id": {"$in": "record"}, "rev": {"$in": "rev"}, "set": {"stage": "claimed"}}, {"op": "fact", "node": {"$in": "record"}, "body": {"kind": "moved"}}]
CLAIM = {"id": "t-claim", "vouched": True, "lease": "take", "opens": "about", "input_schema": SCHEMA, "calls": MOVE}
FINISH = {"id": "t-finish", "lease": "end", "input_schema": SCHEMA, "calls": MOVE}

did.clear()
answer = call.run_declared("ana", "claim_thing", CLAIM, False, {"record": "job-1", "rev": 3}, "s1")
C.add("take: the answer names the lease {job, rev} at the rev the claim left", answer.get("lease") == {"job": "job-1", "rev": 4}, answer)
C.add("take: the session leases the record its first step edited", ("lease", "s1", "job-1", 4) in did, did)
C.add("opens about: the record's about is open, not the record", answer.get("now_open") == "about-1" and ("open", "s1", "about-1") in did, (answer, did))

did.clear()
answer = call.run_declared("ana", "claim_thing", CLAIM, False, {"record": "job-2", "rev": 1}, "s1")
C.add("opens about: a record the caller may not see is never open", answer.get("now_open") is None and not [d for d in did if d[0] == "open"], (answer, did))

# ── which record a tool that no operator vouches for may open: an open record counts as one the caller sent ───────────────────
GROUPS, GET = dict(CLAIM, vouched=False), [{"op": "get", "id": {"$in": "record"}}]
FIXED = dict(GROUPS, lease=None, opens=True, calls=[{"op": "get", "id": "about-1"}])
call.reads.run_reads = lambda me, ops, vouched, table: [{"id": ops[0]["id"], "rev": 1}]
for says, tool, record, opened in (
        ("the record its caller named", dict(GROUPS, opens=True), "job-1", "job-1"), ("nothing that a field of that record names", GROUPS, "job-1", None),
        ("a record its caller named, read", dict(GROUPS, lease=None, opens=True, calls=GET), "about-1", "about-1"),
        ("no record its author named", FIXED, "job-1", None), ("nor when the caller happens to name it too", FIXED, "about-1", None)):
    did.clear(); FakeServer.seen = {"about-1", "job-1"}
    answer = call.run_declared("ana", "group_thing", tool, False, {"record": record, "rev": 3}, "s1")
    C.add("a tool with no vouch opens " + says, answer.get("now_open") == opened and [d[2] for d in did if d[0] == "open"] == ([opened] if opened else []), (answer, did))
FakeServer.seen = {"about-1"}
did.clear(); answer = call.run_declared("ana", "thing", dict(FIXED, vouched=True), False, {"record": "job-1", "rev": 3}, "s1")
C.add("a vouched one opens what its author named", answer.get("now_open") == "about-1", answer)

did.clear()
answer = call.run_declared("ana", "finish_thing", FINISH, False, {"record": "job-1", "rev": 4}, "s1")
C.add("end: the session's lease ends", did == [("lease", "s1", None, None)] and "lease" not in answer, (answer, did))

did.clear()
FakeServer.AGENT.dry = True
answer = call.run_declared("ana", "claim_thing", CLAIM, False, {"record": "job-1", "rev": 3}, "s1")
FakeServer.AGENT.dry = False
C.add("a dry run neither leases nor opens", did == [] and "lease" not in answer, (answer, did))

try:
    call.run_declared("ana", "finish_thing", FINISH, False, {"record": "job-1", "rev": 4}, None)
    C.add("a tool with a lease needs a session (400)", False)
except Fail as refusal:
    C.add("a tool with a lease needs a session (400)", refusal.status == 400, refusal.msg)

# ── inbox ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
roles = inbox.roles_of("ana", " support, Sales!, meetings ,support,")
C.add("roles: person:<id>, then each valid role once, in order", roles == ("person:ana", "support", "meetings"), roles)
C.add("roles: no header is the person alone", inbox.roles_of("ana", None) == ("person:ana",))
C.add("$groups: reads as the caller's group ids, sorted; nothing given is an empty list",
      inbox.with_roles({"any": [{"path": "record.owner", "op": "in", "value": "$groups"}]}, ("person:ana",), {"g2", "g1"})
      == {"any": [{"path": "record.owner", "op": "in", "value": ["g1", "g2"]}]} and inbox.with_roles("$groups", ("person:ana",)) == [])
C.add("$groups: only a where that names it reads the group list", inbox.uses_groups({"all": [{"value": "$groups"}]})
      and not inbox.uses_groups({"all": [{"value": "$me"}, {"value": "$roles"}]}))
C.add("$me: reads as the caller's bare id, nested too; $roles beside it as before",
      inbox.with_roles({"all": [{"path": "record.owner", "op": "eq", "value": "$me"}, {"value": "$roles"}]}, ("person:ana", "sales"))
      == {"all": [{"path": "record.owner", "op": "eq", "value": "ana"}, {"value": ["person:ana", "sales"]}]})

WAITING = {"title": "Waiting work", "kind": "Thing", "show": ["title", "role"], "lim": 2,
           "where": {"all": [{"path": "record.stage", "op": "eq", "value": "waiting"}, {"path": "record.role", "op": "in", "value": "$roles"}]}}
FakeServer.decl = {"inbox:things": WAITING, "inbox:broken": {"title": "x", "kind": "no such kind!", "where": {}}, "web.shell": {"/": "n"}}
FakeReads.answer = {"results": [
    {"id": "a", "kind": "Thing", "body": json.dumps({"kind": "Thing", "title": "Recap the call", "role": "person:ana", "stage": "waiting"})},
    {"id": "b", "kind": "Thing", "body": '{"kind":"Thing","title":"Prep the call","role":"support","how":"a long text cut sh'},
    {"id": "c", "kind": "Thing", "body": "{}"}]}
asked_groups = []
inbox.groups_of = lambda me: asked_groups.append(me) or {"grp-1"}
FakeReads.asked = []
inbox._CACHE.clear()
inbox.read("ana", roles)
C.add("$groups: a read with no declaration naming it never reads the group list", asked_groups == [], asked_groups)
FakeServer.decl = {"inbox:mine": {"title": "Mine", "kind": "Thing", "where": {"all": [{"path": "record.owner", "op": "in", "value": "$groups"}]}}}
FakeReads.asked = []
inbox.read("ana", roles)
C.add("$groups: a declaration naming it reads the caller's groups once and sends them as the value",
      asked_groups == ["ana"] and json.loads(FakeReads.asked[0][1]["where"][0])["all"][0]["value"] == ["grp-1"], (asked_groups, FakeReads.asked))
inbox.groups_of = lambda me: (_ for _ in ()).throw(RuntimeError("db"))
FakeReads.asked = []
inbox.read("ana", roles)
C.add("$groups: no group list matches nothing and fails nothing", json.loads(FakeReads.asked[0][1]["where"][0])["all"][0]["value"] == [], FakeReads.asked)
FakeServer.decl = {"inbox:things": WAITING, "inbox:broken": {"title": "x", "kind": "no such kind!", "where": {}}, "web.shell": {"/": "n"}}
FakeReads.asked = []
inbox._CACHE.clear()
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 1, "result": call.result({"ok": True})})
C.add("inbox: one find a declaration that can be read; the broken one and other keys are skipped", len(FakeReads.asked) == 1, FakeReads.asked)
q = FakeReads.asked[0][1] if FakeReads.asked else {}
where = json.loads(q.get("where", ["{}"])[0])
C.add("inbox: $roles reads as the caller's roles; the kind as declared; one more than lim, to know there is more",
      where["all"][1]["value"] == list(roles) and q["kind"] == ["Thing"] and q["lim"] == ["3"], q)
blk = reply["result"].get("_meta", {}).get(inbox.INBOX_META)
C.add("inbox: the block lists lim items, the shown fields (read from a body cut short too), and says there is more",
      blk == [{"name": "things", "title": "Waiting work", "more": True, "items": [
          {"id": "a", "kind": "Thing", "title": "Recap the call", "role": "person:ana", "new": True},
          {"id": "b", "kind": "Thing", "title": "Prep the call", "role": "support", "new": True}]}], blk)
C.add("inbox: one more text item, after the tool's own answer", len(reply["result"]["content"]) == 2
      and reply["result"]["content"][0]["text"] == json.dumps({"ok": True}) and "Inbox · Waiting work (2+)" in reply["result"]["content"][1]["text"],
      reply["result"]["content"])
C.add("inbox: the tool's own structured answer is unchanged", reply["result"]["structuredContent"] == {"ok": True})

C.add("new: the first reply lists every item, says how many are new, and carries a cursor",
      "Inbox · Waiting work (2+) · 2 new" in reply["result"]["content"][1]["text"] and "Recap the call" in reply["result"]["content"][1]["text"]
      and len(reply["result"]["_meta"].get(inbox.INBOX_CURSOR, "")) == 16, reply["result"])
cursor1 = reply["result"]["_meta"].get(inbox.INBOX_CURSOR)

FakeReads.asked = []
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 2, "result": call.result({"ok": True})})
C.add("inbox: a second call within TTL_S reads nothing again", FakeReads.asked == [], FakeReads.asked)
text2 = reply["result"]["content"][1]["text"]
blk2 = reply["result"]["_meta"][inbox.INBOX_META]
C.add("new: the next reply counts the same items but lists none again; each is marked not new; the cursor is the same",
      text2 == "Inbox · Waiting work 2+ · 0 new" and [i["new"] for i in blk2[0]["items"]] == [False, False]
      and reply["result"]["_meta"][inbox.INBOX_CURSOR] == cursor1, (text2, blk2))
two = [{"name": "a", "title": "Asks", "more": False, "items": [{"id": "x", "new": False}] * 3},
       {"name": "b", "title": "Late", "more": False, "items": [{"id": "y", "new": False}]}]
C.add("quiet: nothing new in any list is one line in all, each title with its count",
      inbox.text_of(two) == "Inbox · Asks 3 · Late 1 · 0 new", inbox.text_of(two))
two[1]["items"] = [{"id": "y", "new": True, "title": "Fix it"}]
C.add("quiet: one new item anywhere gives the headings again, the new one listed",
      inbox.text_of(two) == "Inbox · Asks (3) · nothing new\nInbox · Late (1) · 1 new\n  y  Fix it", inbox.text_of(two))
C.add("new: the cached block itself is never marked", all("new" not in i for one in inbox._CACHE[("ana", tuple(roles), None)][1] for i in one["items"]))

C.add("new: another caller (or other roles) has its own marks: everything is new to it",
      "· 2 new" in inbox.attach("bo", ("person:bo",), {"jsonrpc": "2.0", "id": 9, "result": call.result({})}) ["result"]["content"][1]["text"])

inbox._CACHE.clear()
FakeReads.answer = {"results": [
    {"id": "a", "kind": "Thing", "rev": 2, "body": json.dumps({"kind": "Thing", "title": "Recap the call, changed"})},
    {"id": "d", "kind": "Thing", "rev": 1, "body": json.dumps({"kind": "Thing", "title": "Brand new"})},
    {"id": "b", "kind": "Thing", "body": json.dumps({"kind": "Thing", "title": "Prep the call"})}]}
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 4, "result": call.result({"ok": True})})
text3 = reply["result"]["content"][1]["text"]
C.add("new: a changed item (a new rev) and a new one are listed; the rev is in the block, not in the text line",
      "· 2 new" in text3 and "Recap the call, changed" in text3 and "Brand new" in text3 and "Prep the call" not in text3
      and "  a  Recap the call, changed" in text3 and reply["result"]["_meta"][inbox.INBOX_CURSOR] != cursor1, text3)

inbox._CACHE.clear()
FakeReads.answer = {"results": [{"id": "d", "kind": "Thing", "rev": 1, "body": json.dumps({"kind": "Thing", "title": "Brand new"})}]}
inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 5, "result": call.result({})})
inbox._CACHE.clear()
FakeReads.answer = {"results": [
    {"id": "a", "kind": "Thing", "rev": 2, "body": json.dumps({"kind": "Thing", "title": "Recap the call, changed"})},
    {"id": "d", "kind": "Thing", "rev": 1, "body": json.dumps({"kind": "Thing", "title": "Brand new"})}]}
text4 = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 6, "result": call.result({})})["result"]["content"][1]["text"]
C.add("new: an item that left the block and came back is new again; one still due is not", "· 1 new" in text4 and "Recap the call, changed" in text4 and "Brand new" not in text4, text4)

inbox._CACHE.clear()
FakeReads.answer = {"results": []}
inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 7, "result": call.result({})})
inbox._CACHE.clear()
FakeReads.answer = {"results": [{"id": "d", "kind": "Thing", "rev": 1, "body": json.dumps({"kind": "Thing", "title": "Brand new"})}]}
text5 = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 8, "result": call.result({})})["result"]["content"][1]["text"]
C.add("new: after a read with nothing due, an item that is due again is new", "· 1 new" in text5 and "Brand new" in text5, text5)
inbox._SHOWN.clear()
FakeReads.answer = {"results": [
    {"id": "a", "kind": "Thing", "body": json.dumps({"kind": "Thing", "title": "Recap the call", "role": "person:ana", "stage": "waiting"})},
    {"id": "b", "kind": "Thing", "body": '{"kind":"Thing","title":"Prep the call","role":"support","how":"a long text cut sh'},
    {"id": "c", "kind": "Thing", "body": "{}"}]}

inbox._CACHE.clear()
FakeReads.answer = {"results": []}
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 3, "result": call.result({"ok": True})})
C.add("inbox: nothing waiting adds nothing", "_meta" not in reply["result"] and len(reply["result"]["content"]) == 1, reply)

inbox._CACHE.clear()
FakeReads.refuse = True
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 4, "result": call.result({"ok": True})})
FakeReads.refuse = False
C.add("inbox: a refused read lists nothing and never fails the reply", "_meta" not in reply["result"], reply)

inbox._CACHE.clear()
FakeServer.declared = classmethod(lambda cls: (_ for _ in ()).throw(RuntimeError("down")))
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 5, "result": call.result({"ok": True})})
C.add("inbox: any error reading declarations never fails the reply", reply["result"]["structuredContent"] == {"ok": True} and "_meta" not in reply["result"])
C.add("inbox: no caller or an error answer is left as it is", inbox.attach(None, roles, {"id": 6, "error": {}}) == {"id": 6, "error": {}})

# ── session roles, off the reply path, the task bound ───────────────────────────────────────────────────────────────
FakeServer.declared = classmethod(lambda cls: cls.decl)
sid = "session:local_" + "00000000-0000-4000-8000-00000000a001"
C.add("roles: a real 42-character session id is a role", len(sid[len("session:"):]) == 42 and inbox.roles_of("ana", "sales, " + sid) == ("person:ana", "sales", sid),
      inbox.roles_of("ana", "sales, " + sid))
C.add("roles: a session role of the wrong shape is dropped", inbox.roles_of("ana", "session:local_ZZZ, session:other_1234abcd, session:local_12") == ("person:ana",))

FakeServer.decl = {"inbox:things": WAITING}
FakeReads.answer = {"results": [{"id": "a", "kind": "Thing", "body": json.dumps({"title": "Recap the call", "role": "person:ana"})}]}
slow = threading.Event()
real_find = FakeReads.find
def slow_find(me, q):
    slow.wait(1.0); return real_find(me, q)
FakeReads.find = staticmethod(slow_find)
inbox._CACHE.clear(); FakeReads.asked = []; FakeServer.AGENT.bound = None
t = time.monotonic(); reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 7, "result": call.result({"ok": True})}); took = time.monotonic() - t
C.add("off path: a first read slower than FIRST_WAIT_S does not hold the reply (no block on it)", took < inbox.FIRST_WAIT_S + 0.03 and "_meta" not in reply["result"], took)
slow.set(); time.sleep(0.1)
reply = inbox.attach("ana", roles, {"jsonrpc": "2.0", "id": 8, "result": call.result({"ok": True})})
C.add("off path: the block the background read stored is on a later reply", reply["result"].get("_meta", {}).get(inbox.INBOX_META, [{}])[0].get("items", [{}])[0].get("id") == "a", reply)

key = ("ana", tuple(roles), None)
inbox._CACHE[key] = (time.monotonic() - inbox.TTL_S - 1, [{"name": "things", "title": "Old", "items": [], "more": False}])
slow.clear(); FakeReads.asked = []
t = time.monotonic(); blk = inbox.block("ana", roles); took = time.monotonic() - t
C.add("off path: a stale block is served at once", blk[0]["title"] == "Old" and took < 0.01, (blk, took))
slow.set(); time.sleep(0.1)
C.add("off path: one background read refreshed it", len(FakeReads.asked) == 1 and inbox._CACHE[key][1][0]["title"] == "Waiting work", inbox._CACHE[key])
FakeReads.find = staticmethod(real_find)

seen_bound = []
def bound_find(me, q):
    seen_bound.append(getattr(FakeServer.AGENT, "bound", None)); return {"results": [{"id": "only-for-task", "kind": "Thing", "body": "{}"}]}
FakeReads.find = staticmethod(bound_find)
inbox._CACHE.clear()
FakeServer.AGENT.bound = "task-7"
b1 = inbox.block("ana", roles); time.sleep(0.05)
FakeServer.AGENT.bound = None
FakeReads.find = staticmethod(lambda me, q: {"results": []})
b2 = inbox.block("ana", roles); time.sleep(0.05)
C.add("bound: the background read runs under the request's task bound", seen_bound == ["task-7"], seen_bound)
C.add("bound: a block read under a task bound is never served to the same person's other token",
      b1 and b1[0]["items"][0]["id"] == "only-for-task" and b2 == [] and ("ana", tuple(roles), "task-7") in inbox._CACHE, (b1, b2))
FakeReads.find = staticmethod(real_find)

key = ("ana", tuple(roles), None)
FakeReads.find = staticmethod(lambda me, q: (_ for _ in ()).throw(RuntimeError("db down")))
inbox._CACHE[key] = (time.monotonic() - inbox.MAX_AGE_S - 1, [{"name": "things", "title": "Ancient", "items": [], "more": False}])
C.add("max age: a block older than MAX_AGE_S is never served", inbox.block("ana", roles) == [])
time.sleep(0.05)
real_thread = threading.Thread
class NoThread:
    def __init__(self, *a, **k): pass
    def start(self): raise RuntimeError("can't start new thread")
threading.Thread = NoThread
inbox._CACHE.clear()
r1 = inbox.block("ana", roles)
C.add("no thread: no flight is left behind, the next call tries again", r1 == [] and key not in inbox._FLIGHT, inbox._FLIGHT)
threading.Thread = real_thread
FakeReads.find = staticmethod(real_find)

C.done("lease and inbox (offline)")

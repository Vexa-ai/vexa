"""A declared read tool's `connection` step (connections.reader_read: an agent reads a
call's transcript over MCP), offline: it runs the door's reader path for one node and nothing more. Only a reader call the settings
name, whoever the caller is; the node as node_owner finds it, a refusal recorded and answered "not found"; the args the node's own
body fields, never the caller's; the request worker.door_request's, under the owner's Grant, by the caller; pick/after/lim slice
the answer; with connections off, nothing.
  python3 core/tests/api/connections/test_connections_reader.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls
from core.api.connections import reader
from core.api.records import keys
from core.api.connections import broker
from core.api.connections import own_keys
from core.tests import client
from core.tests.api.stand_in import stand_in
import os, sys

C = client.Checks()


class FakeServer:
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra


stand_in(FakeServer)
ME, OWNER, NODE = keys.fid(7), keys.fid(8), keys.fid(9)
SETTINGS = {"connection": "vexa-meetings", "automation": keys.fid(2), "broker": "b", "kind": "Transcript",
            "reader_calls": {"transcript.get": {"platform": "platform", "native_meeting_id": "native_meeting_id"}}}
BODY = {"kind": "Transcript", "platform": "zoom", "native_meeting_id": "12345678900"}
SENT, REFUSED = [], []
OWNERS = {NODE: (OWNER, "u1", BODY)}
calls.CFG = {"on": True}
reader.door_settings = lambda: SETTINGS
reader.node_owner = lambda me, tid, d, want_body=False: OWNERS.get(tid, (None, "none"))
calls.record_refusal = lambda me, st: REFUSED.append((me, st)) or True
own_keys.record = lambda me, rid: None        # no record of a person's own service
SEGS = [{"speaker": "A", "start": i, "text": "line %d" % i} for i in range(450)]
def door_request(person, connection, call, args, automation, broker, press=None, by=None, relay=False):
    SENT.append({"person": person, "connection": connection, "call": call, "args": args, "by": by, "press": press})
    return 200, {"id": 1, "segments": SEGS}
broker.door_request = door_request


def fails(f, status):
    try: f()
    except FakeServer.Fail as e: return e.status == status
    return False


# a call the settings do not name for a reader: refused before anything is sent, whoever asks (bot.start, a list, a live stream)
C.add("a write call (bot.start) is refused, nothing sent", fails(lambda: reader.reader_read(ME, NODE, "bot.start"), 404) and not SENT)
C.add("a call the settings do not name is refused", fails(lambda: reader.reader_read(ME, NODE, "meetings.list"), 404) and not SENT)
C.add("the owner too reads only a reader call", fails(lambda: reader.reader_read(OWNER, NODE, "bot.stop"), 404) and not SENT)
# a node the caller may not read (or not one node_owner resolves): recorded, "not found", nothing sent
C.add("an unknown node is refused and recorded", fails(lambda: reader.reader_read(ME, keys.fid(99), "transcript.get"), 404)
        and REFUSED == [(ME, "none")] and not SENT)
C.add("a node that is not an id is refused", fails(lambda: reader.reader_read(ME, "zoom/12345678900", "transcript.get"), 400) and not SENT)
# the node's own fields are the args; the owner's Grant carries it, the caller is by
a = reader.reader_read(ME, NODE, "transcript.get")
C.add("one request, as the owner, by the caller", len(SENT) == 1 and SENT[0]["person"] == OWNER and SENT[0]["by"] == ME and SENT[0]["press"] is None)
C.add("its args are the node's own fields", SENT[0]["args"] == {"platform": "zoom", "native_meeting_id": "12345678900"})
C.add("the whole answer without pick", a == {"id": 1, "segments": SEGS})
# a node whose body lacks a bound field: not found, nothing sent
OWNERS[keys.fid(10)] = (OWNER, "u1", {"kind": "Transcript", "platform": "zoom"})
SENT.clear()
C.add("a node missing a bound field is refused", fails(lambda: reader.reader_read(ME, keys.fid(10), "transcript.get"), 404) and not SENT)
# pick, after, lim
p = reader.reader_read(ME, NODE, "transcript.get", "/segments")
C.add("pick: the first 200 by default, total and next", len(p["items"]) == 200 and p["total"] == 450 and p["next"] == 200 and p["items"][0]["start"] == 0)
p = reader.reader_read(ME, NODE, "transcript.get", "/segments", 400, 100)
C.add("after and lim: the tail, no next", [x["start"] for x in p["items"]] == list(range(400, 450)) and p["next"] is None)
C.add("a lim past 500 falls back to 200", len(reader.reader_read(ME, NODE, "transcript.get", "/segments", 0, 9999)["items"]) == 200)
C.add("a pick that names no list is refused", fails(lambda: reader.reader_read(ME, NODE, "transcript.get", "/id"), 404))
C.add("a pick that is not a pointer is refused", fails(lambda: reader.reader_read(ME, NODE, "transcript.get", "segments[0]"), 400))
# the broker's refusal comes back as the core's
broker.door_request = lambda *x, **k: (409, broker.DoorRefusal(status="refused", reason="connect first"))
C.add("no Grant: the door's 409 comes back", fails(lambda: reader.reader_read(ME, NODE, "transcript.get"), 409))
def words(f):
    try: f()
    except FakeServer.Fail as e: return e.msg
C.add("no Grant: the refusal says why", words(lambda: reader.reader_read(ME, NODE, "transcript.get")) == "connect first")
broker.door_request = lambda *x, **k: (409, {"status": "refused", "reason": "grant_call_undeclared"})
C.add("the broker's own refusal word reaches the node's owner", words(lambda: reader.reader_read(OWNER, NODE, "transcript.get")) == "grant_call_undeclared")
C.add("...but not another reader: the owner's connection state is the owner's", words(lambda: reader.reader_read(ME, NODE, "transcript.get")) == "the connection refused")
broker.door_request = lambda *x, **k: (403, broker.DoorRefusal(status="refused", reason="not_covered: this connection does not allow transcript.get"))
C.add("the owner's Grant leaving the call out is the owner's: another reader is told only that the connection refused",
      words(lambda: reader.reader_read(ME, NODE, "transcript.get")) == "the connection refused")
broker.door_request = lambda *x, **k: (409, {"status": "refused", "reason": "connect first"})
C.add("a broker answer that only reads like the door's is not the door's", words(lambda: reader.reader_read(ME, NODE, "transcript.get")) == "the connection refused")
broker.door_request = lambda *x, **k: (502, {"status": "failed", "reason": "the broker did not answer (TimeoutError)"})
C.add("a broker fault is named only as a fault", words(lambda: reader.reader_read(ME, NODE, "transcript.get")) == "the connection failed")
# connections off: nothing at all
calls.CFG = None
C.add("connections off: not found", fails(lambda: reader.reader_read(ME, NODE, "transcript.get"), 404))
C.done("connections_reader_test")

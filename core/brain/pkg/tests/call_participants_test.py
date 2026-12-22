"""call_participants_test.py · who was in each call, for every user, from the meetings service, read as the person.
Meetings' ParticipantsFromSweep, compiled, and the core worker's own request step run on it without a database (a stub world,
as grant_trigger_test does). Run from core/brain/ after bin/materialise: PYTHONPATH=.:core/api python3 pkg/tests/call_participants_test.py"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES
from pkg import disk
from pkg.compiler import compile_package
from pkg.corepath import core_path

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


def text(v): return v.decode("utf-8") if isinstance(v, bytes) else v


meet = compile_package(disk.from_disk(PACKAGES), "meetings")   # the core's own check_automation and check_mapping run here
auto = [json.loads(text(v)) for k, v in meet.items() if "participants-from-sweep" in k.lower() and not k.endswith("seed.json")]
auto = auto[0] if auto else {}
check("Meetings compiles ParticipantsFromSweep, the core's own checks passing", bool(auto), sorted(meet)[:5])
check("set off by each completed call the person's own Vexa list shows (a mapped VexaBot row), never a schedule of its own",
      auto.get("trigger") == {"on": "fact", "kind": "VexaBot", "fact_kind": "mapped"}, auto.get("trigger"))
steps = auto.get("steps") or []
acts = [s.get("action") for s in steps]
check("steps: require no job filed yet, ask, keep the sitting and the names, file the linking job About the call, then close the guard",
      acts == ["require", "request", "set_field", "set_field", "create", "link", "set_field"], acts)
st = dict(enumerate(steps))
check("a Meeting whose people job is filed is never asked again (the guard reads people_job, written last)",
      st.get(0, {}).get("field") == "people_job" and st[0].get("value") is None and st[0]["on"].get("prefix") == "vexa_meeting", st.get(0))
req = st.get(1, {})
check("asked as the person whose bot it was (their Grant), for the call's platform and code: no shared key, no browser",
      req.get("call") == "meeting.participants" and req.get("as") == {"copy": "fact.fields.person"}
      and req.get("args") == {"platform": {"copy": "fact.fields.platform"}, "native_meeting_id": {"copy": "fact.fields.native_meeting_id"}}, req)
check("the sitting the service answered for first (participants_from = answer.meeting_id), written again on a rerun",
      st.get(2, {}).get("field") == "participants_from" and st[2].get("value") == {"copy": "answer.meeting_id"} and "from" not in st[2], st.get(2))
check("the answer's participants, written again on a rerun (no from), before the job: the job always finds them",
      st.get(3, {}).get("field") == "participants" and st[3].get("value") == {"copy": "answer.participants"} and "from" not in st[3]
      and st[3]["on"].get("prefix") == "vexa_meeting", st.get(3))
check("then the job (vexa_people:<id>, About the call), and people_job = filed last: a failure anywhere reruns it all on the next sweep",
      st.get(4, {}).get("key", {}).get("prefix") == "vexa_people" and st.get(5, {}).get("src", {}).get("prefix") == "vexa_people"
      and st[5].get("kind") == 103 and st.get(6, {}).get("field") == "people_job" and st[6].get("value") == "filed" and "from" not in st[6], [st.get(i) for i in (4, 5, 6)])
conn = [json.loads(text(v)) for k, v in meet.items() if "vexa-meetings" in k.lower() and k.endswith(".json") and not k.endswith("seed.json") and '"calls"' in text(v)]
keep = (((conn[0] if conn else {}).get("calls") or {}).get("meeting.participants") or {}).get("keep")
check("the broker keeps the answer's sitting id and the invitees' emails", keep == ["meeting_id", "participants.name", "participants.email", "participants.source"], keep)
rows = [json.loads(text(v)) for k, v in meet.items() if "bot-rows" in k.lower() and not k.endswith("seed.json")]
f = (rows[0] if rows else {}).get("fields") or {}
check("the sweep's rows keep the call's platform and code", f.get("platform") == "platform" and f.get("native_meeting_id") == "native_meeting_id", f)

calls = compile_package(disk.from_disk(PACKAGES), "calls")
mt = [json.loads(text(v)) for k, v in calls.items() if k == "types/Meeting.json"]
check("Calls' Meeting declares participants", bool(mt) and "participants" in json.dumps(mt[0]), sorted(calls)[:5])

# ── the core worker's own request step, on this automation's request, in a stub world (no database, no broker) ──────────────
sys.path.insert(0, core_path("api"))
import worker as W, automations as A
ME, OP, WID = "f79d8f5b-0000-4000-8000-000000000001", "0e000000-0000-4000-8000-000000000001", "0c000000-0000-4000-8000-000000000001"
PERSON, ROW, AUT, ITEM, GRANT = ("aaaaaaaa-0000-4000-8000-000000000001", "b0b0b0b0-0000-4000-8000-000000000001", "a0a0a0a0-0000-4000-8000-000000000001",
                                 "1e1e1e1e-0000-4000-8000-000000000001", "6a6a6a6a-0000-4000-8000-000000000001")
sent, asked = [], []
W.LIMS = {"request_retries": 2}
W.read = lambda caller, nid, kinds=None: {"id": nid, "body": {"kind": "VexaBot", "vexa_id": "42860"}, "can_change": True, "facts": []}
W.record = lambda op, node, body, cause: None
W.broker_call = lambda req: sent.append(req) or {"v": 1, "request_id": req["request_id"], "status": "ok",
                                                  "answer": {"participants": [{"name": "Hutterer, Tobias", "source": "speaker"}]}}
W.grant_of = lambda p, conn, me: GRANT
W.grant_problem = lambda g, facts, p, conn, me, svc, call=None: asked.append((p, conn, me, call)) or None
w = object.__new__(W.Worker); w.op, w.wid = OP, WID; w.broker = lambda: "svc"
w.wrote = lambda ctx, cause, aid, node, what: cause
ctx = {"node": ROW, "record": {"kind": "VexaBot", "vexa_id": "42860"}, "run_as": ME, "seen": [], "lim": {"chain_seen": 50, "chain_revisits": 5},
       "fact": {"kind": "mapped", "fields": {"status": "completed", "person": PERSON, "platform": "teams", "native_meeting_id": "9381"}}}
try:
    w.request(1, req, ctx, dict(auto, run_as=ME), AUT, ITEM, W.item_cause(AUT, 1, ITEM, 1)); err = None
except Exception as e:
    err = e
r = sent[0] if sent else {}
check("worker: from a mapped row, the request goes out as the row's person, with that person's Grant and run_as",
      err is None and r.get("as") == PERSON and r.get("grant") == GRANT and r.get("run_as") == ME, (err, r))
check("worker: the call's platform and code from the row", r.get("args") == {"platform": "teams", "native_meeting_id": "9381"}, r.get("args"))
check("worker: the person's Grant is checked for this call, for this automation's identity", asked[:1] == [(PERSON, "vexa-meetings", ME, "meeting.participants")], asked)
check("worker: the answer stays for the next step (set_field copies answer.participants)",
      A.value({"copy": "answer.participants"}, ctx) == (True, [{"name": "Hutterer, Tobias", "source": "speaker"}]))

# ── and the core's own Grant test (grant_problem, unstubbed) on a Grant as sign-in writes it (FirstGrant: no `calls` list) ──────────
import datetime, types
import importlib; W2 = importlib.reload(W)                                         # the worker module as shipped, no stubs
W2.S = types.SimpleNamespace(erased=lambda p: False)
BROKER = "b0000000-0000-4000-8000-000000000001"
now = datetime.datetime.now(datetime.timezone.utc)
def grant(**extra):
    body = dict({"kind": "Grant", "connection": "vexa-meetings", "person": PERSON, "automation": ME,
                 "expires": (now + datetime.timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")}, **extra)
    return {"by": PERSON, "at": now.isoformat(), "body": json.dumps(body)}, [{"by": BROKER, "body": {"kind": "grant", "state": "active"}}]
g, f = grant()
check("core: a sign-in Grant (no calls list) covers meeting.participants for Meetings' identity",
      W2.grant_problem(g, f, PERSON, "vexa-meetings", ME, BROKER, "meeting.participants") is None,
      W2.grant_problem(g, f, PERSON, "vexa-meetings", ME, BROKER, "meeting.participants"))
g, f = grant(calls=["transcript.get"])
check("core: a Grant listing other calls refuses it (so the list, if ever added, must name it)",
      W2.grant_problem(g, f, PERSON, "vexa-meetings", ME, BROKER, "meeting.participants") == "the grant does not cover meeting.participants")
g, f = grant()
check("core: another identity's request is refused under this Grant",
      W2.grant_problem(g, f, PERSON, "vexa-meetings", OP, BROKER, "meeting.participants") is not None)

print("\ncall participants: %s" % ("all hold" if not fails else "%d FAIL" % len(fails)))
sys.exit(1 if fails else 0)

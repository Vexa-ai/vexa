"""Recorder · calls read from an outside recorder with the service's own key, and the jobs its events start."""
from pkg import Automation, Collection, Connection, Declaration, Package, copy, do, fact, fact_on, seed
from base import About
from calls import FollowPractice, RecapPractice
from jobs import MakeAgentJob


class RecorderRecords(Collection):
    """Where the recorder's events start jobs."""


class RecordedCalls(Declaration):
    """A collection each account gets, for the calls recorded for it."""
    key = "account.new:recorded-calls"
    value = {"body": {"kind": "Collection", "name": "Recorded calls"}, "rights": []}


class RecordedCallsSeen(Declaration):
    """Who else may see that collection."""
    key = "account.right:recorded-calls:@seed:operator:group"
    value = {"kind": "see"}


class Recorder(Connection):
    """An example call recorder."""
    name = "example-recorder"
    host = "recorder.example.com"
    auth = "service"
    hook = {"path": "/hooks/example-recorder", "signature": "webhook.v1", "keep": ["event_type", "call_id", "meeting"]}
    calls = {"transcript.get": {"method": "GET", "path": "/transcript", "args": ["platform", "native_meeting_id"], "money": False},
             "account.balance": {"method": "GET", "path": "/balance", "args": [], "money": False}}
    interval = 86400
    events = ["call.started", "call.ended"]


class RecapFromHook(Automation):
    """a call the recorder says has ended is summed up"""
    scope = RecorderRecords
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == "example-recorder", fact.body.event_type == "call.ended"]
    steps = [do.use(MakeAgentJob, title=RecapPractice.job, practice="Meeting", role="meetings", in_=RecorderRecords,
                    key={"key": copy(fact.body.call_id), "space": seed("operator:group"), "prefix": "recorder_recap"},
                    fields={"call_id": copy(fact.body.call_id)}),
             do.link(src={"key": copy(fact.body.call_id), "space": seed("operator:group"), "prefix": "recorder_recap"},
                     dst=copy(fact.body.meeting), kind=About)]
    interval = 86400


class FollowFromHook(Automation):
    """a call the recorder says has started is followed"""
    scope = RecorderRecords
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == "example-recorder", fact.body.event_type == "call.started"]
    steps = [do.use(MakeAgentJob, title="Follow this call", job=FollowPractice.job, practice="Meeting", role="meetings", in_=RecorderRecords,
                    key={"key": copy(fact.body.call_id), "space": seed("operator:group"), "prefix": "recorder_follow"},
                    fields={"call_id": copy(fact.body.call_id)}, more=" Stop when it ends."),
             do.link(src={"key": copy(fact.body.call_id), "space": seed("operator:group"), "prefix": "recorder_follow"},
                     dst=copy(fact.body.meeting), kind=About)]
    interval = 86400


package = Package("Recorder", "1.0.0", uses={"Base": "^1.1", "Calls": "^1.0", "Jobs": "^1.0"})

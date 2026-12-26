"""Tools that read a meetings API with the caller's own key. What a key may read is decided by that API alone."""
from pkg import Field, Ref, Tool, arg, do

from ..models.gateway import KeyConnection


class ConnectMeetings(Tool):
    """Prepare the connection to a meetings API. The next read answers with a link where the person enters their own API key;
    never ask for the key in a chat. Use the host the operator named: this deployment's gateway, or a public one."""
    host = Field(max=253, required=True, note="the host name alone, such as api.cloud.vexa.ai")
    steps = [do.create(as_="connection", body={
        "kind": "KeyConnection", "service": "Meetings", "host": arg.host,
        "why": "To read your meetings and their transcripts.",
        "key_hint": "An API key of your own meetings account that may read transcripts.",
        "key_in": "X-API-Key",
        "calls": {
            "meetings.list": {"path": "/meetings", "args": ["limit", "offset"], "reads": "your meetings"},
            "transcript.get": {"path": "/transcripts/{platform}/{native_id}", "args": ["platform", "native_id"],
                               "reads": "one meeting's transcript"},
        },
        "check": {"call": "meetings.list", "args": {"limit": 1}},
    })]


class ListMyMeetings(Tool):
    """List the caller's meetings from the meetings API, newest first."""
    connection = Ref(KeyConnection, required=True)
    limit = Field(max=3, required=True, note="how many, such as 20")
    offset = Field(max=6, required=True, note="how many to pass over, 0 to start")
    steps = [do.connection(node=arg.connection, call="meetings.list", args={"limit": arg.limit, "offset": arg.offset})]


class ReadMyTranscript(Tool):
    """Read one of the caller's transcripts from the meetings API. Keep it with save_meeting."""
    connection = Ref(KeyConnection, required=True)
    platform = Field(max=40, required=True)
    native_id = Field(max=200, required=True)
    steps = [do.connection(node=arg.connection, call="transcript.get",
                           args={"platform": arg.platform, "native_id": arg.native_id})]

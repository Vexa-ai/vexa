"""One line per event in the shape of logevent.v1, and one trace id through a request."""
import io
import json
from pathlib import Path

import jsonschema
import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from vexa_shared import logs
from vexa_shared.logs import trace

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
SCHEMA = json.loads((CONTRACTS / "logevent.v1/logevent.schema.json").read_text())
LINE = {"$defs": SCHEMA["$defs"], **SCHEMA["$defs"]["LogEvent"]}
log_event = logs.make_log_event("runtime")


@pytest.fixture
def lines():
    sink = []
    logs.capture(sink)
    yield sink
    logs.capture(None)
    for line in sink:
        jsonschema.validate(line, LINE)


def client(middleware):
    async def answer(request):
        logs.set_user_id(7)
        logs.set_session("agent-u1-chat-th1")
        log_event("inside", audience="system")
        return JSONResponse({"trace_id": request.state.trace_id}, headers={"X-Trace-Id": "another"})

    async def fail(request):
        raise ValueError("no")

    app = Starlette(routes=[Route("/ok", answer), Route("/fail", fail)])
    app.add_middleware(middleware)
    return TestClient(app, raise_server_exceptions=False)


def test_a_callers_trace_id_is_kept_and_sent_back(lines):
    answer = client(logs.make_trace_middleware()).get("/ok", headers={"X-Trace-Id": "t-1"})
    assert answer.headers.get_list("x-trace-id") == ["t-1"]
    assert answer.json() == {"trace_id": "t-1"}
    assert [(l["event"], l["trace_id"], l["user_id"], l["session"]) for l in lines] == [
        ("inside", "t-1", 7, "agent-u1-chat-th1")]


def test_a_trace_id_is_made_when_there_is_none_and_nothing_stays_after_the_request(lines):
    web = client(logs.make_trace_middleware())
    first, second = web.get("/ok").headers["x-trace-id"], web.get("/ok").headers["x-trace-id"]
    assert len(first) == 32 and first != second
    assert (logs.get_trace_id(), trace.get_user_id(), logs.get_session()) == (None, None, None)


def test_a_line_when_a_request_arrives_and_one_when_it_is_answered(lines):
    client(logs.make_trace_middleware(log_event)).get("/ok?token=secret")
    received, _, completed = lines
    assert (received["event"], received["fields"]) == ("request_received", {"method": "GET", "path": "/ok"})
    assert (completed["event"], completed["level"], completed["fields"]["status"]) == ("request_completed", "debug", 200)
    assert "secret" not in json.dumps(lines)


def test_a_line_when_a_request_fails(lines):
    client(logs.make_trace_middleware(log_event)).get("/fail")
    assert [l["event"] for l in lines] == ["request_received", "request_failed"]
    assert lines[1]["fields"] == {"method": "GET", "path": "/fail", "error": "ValueError"}


def test_at_the_edge_only_the_arrival_is_written(lines):
    web = client(logs.make_trace_middleware(log_event, edge=True))
    web.get("/ok")
    web.get("/ok", headers={"X-Trace-Id": "t-1"})
    arrivals = [l for l in lines if l["event"] != "inside"]
    assert [(l["event"], l["span"], l["fields"]["minted"]) for l in arrivals] == [
        ("request_received", "edge", True), ("request_received", "edge", False)]


def test_a_value_json_cannot_hold_never_breaks_the_caller():
    out = io.StringIO()
    log_event("odd", audience="system", fields={"path": Path("/x")}, stream=out)
    assert json.loads(out.getvalue())["fields"] == {"path": "/x"}
    log_event("closed", audience="system", stream=object())


def test_the_trace_header_for_another_service():
    assert logs.trace_headers() == {}
    token = logs.set_trace_id("t-1")
    assert logs.trace_headers() == {"X-Trace-Id": "t-1"}
    logs.reset_trace_id(token)

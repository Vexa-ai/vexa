"""A tool argument whose type is a nested model travels to this edge's surface WHOLE.

Published as an open object, a closed argument is filled by guessing and refused one hop later.
`bind._inline` resolves the route's `$ref`s and `register._publish_as` carries the result onto the
tool, so the tool lists every allowed key and the MCP refuses any other one by name, before anything
is forwarded.
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from typed_tools import app as _app


def _closed(schema):
    return next(b for b in schema["anyOf"] if b.get("type") == "object")


def test_the_setup_argument_lists_every_allowed_key_and_no_other():
    app = _app([])
    tool = next(t for t in app.state.mcp.tools if t.name == "connection_request")
    setup = _closed(tool.inputSchema["properties"]["setup"])
    assert set(setup["properties"]) == {"endpoint", "header", "oauth", "fields"}
    assert setup["additionalProperties"] is False
    assert _closed(setup["properties"]["oauth"])["additionalProperties"] is False
    assert setup["properties"]["fields"]["items"]["additionalProperties"] is False


def test_a_key_outside_it_is_refused_by_name_before_anything_is_forwarded():
    seen = []
    with TestClient(_app(seen)) as client:
        head = {"Authorization": "Bearer k", "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json"}
        r = client.post("/mcp", headers=head, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}}})
        head["Mcp-Session-Id"] = r.headers["mcp-session-id"]
        client.post("/mcp", headers=head, json={"jsonrpc": "2.0", "method": "notifications/initialized"})

        def call(setup):
            return client.post("/mcp", headers=head, json={
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "connection_request",
                           "arguments": {"provider": "custom_secret", "label": "Telegram",
                                         "setup": setup}}}).json()["result"]

        refused = call({"endpoint": "https://api.example.test/v1", "service": "Telegram"})
        assert refused["isError"] is True and "'service'" in json.dumps(refused)
        assert seen == []

        ok = call({"endpoint": "https://api.example.test/v1",
                   "fields": [{"name": "chat_id", "label": "Chat ID"}]})
        assert ok["isError"] is False
        assert json.loads(seen[-1].content)["setup"] == {
            "endpoint": "https://api.example.test/v1", "fields": [{"name": "chat_id", "label": "Chat ID"}]}


def test_an_open_object_argument_stays_open():
    """`FlowSubmission.params`-style open objects are not closed by this: only a route's own closed
    model is published as one."""
    from vexa_mcp import register
    assert not register._declares_keys({"type": "object", "additionalProperties": True})
    assert not register._declares_keys({"anyOf": [{"type": "object"}, {"type": "null"}]})

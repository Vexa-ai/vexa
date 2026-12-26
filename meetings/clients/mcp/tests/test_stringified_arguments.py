"""An array or object argument that arrives as its JSON text is read as the value it spells.

A string that is the JSON of an array (for an array argument) or of an object (for an object
argument) is decoded before the schema check; a bare string for an array of strings is one item;
anything else is still refused by the schema, unchanged.
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from typed_tools import app as _app


def _session(client):
    head = {"Authorization": "Bearer k", "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json"}
    r = client.post("/mcp", headers=head, json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "0"}}})
    head["Mcp-Session-Id"] = r.headers["mcp-session-id"]
    client.post("/mcp", headers=head, json={"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(arguments):
        return client.post("/mcp", headers=head, json={
            "jsonrpc": "2.0", "id": 9, "method": "tools/call",
            "params": {"name": "record_upsert", "arguments": arguments}}).json()["result"]
    return call


def test_json_text_for_an_array_and_for_objects_is_read_as_the_value():
    seen = []
    with TestClient(_app(seen)) as client:
        call = _session(client)
        ok = call({"name": "Weekly sync",
                   "facts": json.dumps(["They agreed to ship on Friday."]),
                   "fields": json.dumps({"when": "2026-10-13", "who": "Ada Lovelace"}),
                   "dates": json.dumps({"held_at": "2026-10-13T10:00:00Z"})})
        assert ok["isError"] is False, ok
        sent = json.loads(seen[-1].content)
        assert sent["facts"] == ["They agreed to ship on Friday."]
        assert sent["fields"] == {"when": "2026-10-13", "who": "Ada Lovelace"}
        assert sent["dates"] == {"held_at": "2026-10-13T10:00:00Z"}


def test_a_bare_string_for_a_list_of_strings_is_one_item():
    seen = []
    with TestClient(_app(seen)) as client:
        ok = _session(client)({"name": "Launch",
                               "facts": "It ships on Friday."})
        assert ok["isError"] is False, ok
        assert json.loads(seen[-1].content)["facts"] == ["It ships on Friday."]


def test_a_value_of_the_wrong_kind_is_still_refused():
    seen = []
    with TestClient(_app(seen)) as client:
        refused = _session(client)({"name": "Weekly sync",
                                    "dates": json.dumps(["not", "an", "object"])})
        assert refused["isError"] is True
        assert seen == []

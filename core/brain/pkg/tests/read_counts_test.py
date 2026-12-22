"""Plan read telemetry must distinguish pagination, retries and overlapping chunks."""
from where import OPEN
from pkg import wire

wire.by_reset(True)
for tool, args in [
    ("find", {"kind": "example"}),
    ("find", {"kind": "example", "cursor": "page"}),
    ("find", {"cursor": "page", "kind": "example"}),
    ("get_nodes", {"ids": "a,b"}),
    ("get_nodes", {"ids": "b,c"}),
    ("get_nodes", {"ids": "a,b", "fields": "kind"}),
    ("get_node", {"id": "c", "facts_before": "page"}),
]:
    wire.slowest(tool, args, 0, 0)
counts = wire.finish_reads()
assert counts["find"] == dict(calls=3, repeats=1, pages=2, ids=0, repeated_ids=0)
assert counts["get_nodes.thin"] == dict(calls=2, repeats=0, pages=0, ids=4, repeated_ids=1)
assert counts["get_nodes.kind"]["repeated_ids"] == 0
assert counts["get_node"]["pages"] == 1
assert all(type(v) is int for row in counts.values() for v in row.values())
wire.by_reset(True)
assert wire.finish_reads() == {}
wire.by_reset()
assert wire.finish_reads() is None

from io import BytesIO
from unittest.mock import patch

response = BytesIO(b"{}")
response.headers, response.status = {}, 200
wire.by_reset(True)
with patch.object(wire.urllib.request, "urlopen", side_effect=[TimeoutError(), response]), patch.object(wire.time, "sleep") as pause:
    assert wire.http("POST", "https://example.invalid", {"method": "tools/call", "params": {"name": "find"}}, resend=True)[0] == 200
    pause.assert_called_once_with(2)
transport = wire.finish_reads()["find.transport"]
assert transport.pop("headers_ms") >= 0
assert transport == dict(rpc_attempts=1, http_attempts=2, timeout=1, network_retries=1, network_pause_s=2, responses=1)

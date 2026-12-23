"""Exercise the actual RPC encoder without a server or credentials."""
import json
from unittest.mock import patch

from where import OPEN
from pkg import wire


def client():
    return wire.Mcp("https://example.invalid", "fixture")


def batch(text):
    return {"name": "batch", "arguments": {"ops": [{"op": "node", "body": text}], "dry_run": True}}


def encode(text):
    with patch.object(wire, "http", return_value=(413, {}, b"")) as send:
        try:
            client().rpc("tools/call", batch(text))
        except wire.Refused as exc:
            if send.called:
                assert send.call_count == 1
                raw = send.call_args.args[2]
                assert str(len(raw)) in str(exc) and "HTTP 413: batch" in str(exc)
                assert json.loads(raw)["params"] == batch(text)
                return raw
            assert "including JSON-RPC" in str(exc)
            return None
    raise AssertionError("request should be refused")


size = 8 << 20
room = size - len(encode(""))
text = "界" * (room // 3) + "x" * (room % 3)
assert len(json.dumps(batch(text)).encode()) > size
assert len(encode(text)) == size
assert encode(text + "x") is None
with patch.object(wire, "http", side_effect=[(524, {}, b""), (413, {}, b"")]) as send, patch.object(wire, "sleep"):
    try:
        client().rpc("tools/call", batch("界"))
    except wire.Refused as exc:
        assert "HTTP 413" in str(exc)
    assert send.call_count == 2 and send.call_args_list[0].args[2] == send.call_args_list[1].args[2]

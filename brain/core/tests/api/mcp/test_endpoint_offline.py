"""The /mcp endpoint's handling of a tool call's params (mcp/endpoint.py handle), offline: params that are not an object get the
JSON-RPC error -32602 and no tool runs; arguments that are not an object, given directly or through call_tool, are refused 400.
  python3 core/tests/api/mcp/test_endpoint_offline.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import endpoint
from core.api.records import keys
from core.api.request import errors
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks()
ME = keys.fid(7)


def answer(msg):
    try: return endpoint.handle(ME, msg)
    except Exception as e: return type(e).__name__


for p in ([1], [{"name": "whoami"}], "x", 3):
    a = answer({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": p})
    C.add("tools/call with params %r: error -32602" % (p,), isinstance(a, dict) and a.get("id") == 1 and (a.get("error") or {}).get("code") == -32602, a)
from core.api.tools import call
for name, args in (("whoami", "x"), ("whoami", [1]), ("call_tool", {"name": "any_tool", "args": "x"})):
    try: call.call_tool(ME, name, args); a = "ran"
    except errors.Fail as f: a = (f.status, f.msg)
    except Exception as e: a = type(e).__name__
    C.add("%s with arguments %r: refused 400, nothing runs" % (name, args), isinstance(a, tuple) and a[0] == 400, a)
C.add("a notification with params that are not an object: no answer", answer({"jsonrpc": "2.0", "method": "notifications/x", "params": [1]}) is None)
C.add("ping with no params: answered", (answer({"jsonrpc": "2.0", "id": 2, "method": "ping"}) or {}).get("result") == {})
C.done("mcp_endpoint_offline")

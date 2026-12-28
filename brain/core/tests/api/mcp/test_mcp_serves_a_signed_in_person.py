"""/mcp, as a connector meets it: without a bearer it is 401 and runs nothing (where to sign in is said only where Google sign-in is
configured, which a stand is not); with one it answers initialize, lists the
person's tools, runs whoami as that person, and refuses params that are not an object with -32602 and nothing run."""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
with lib.Api("door_mcp") as api:
    ana = api.person("Ana")
    st, a = api.call("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}})
    C.add("no bearer: 401, nothing runs", st == 401 and "result" not in str(a), (st, a))
    st, a = api.mcp(ana.tok, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
    C.add("initialize: answered with tools among its capabilities", st == 200 and "tools" in str((a or {}).get("result", {}).get("capabilities")), (st, a))
    st, a = api.mcp(ana.tok, "tools/list", {}, 2)
    names = [t.get("name") for t in ((a or {}).get("result") or {}).get("tools", [])]
    C.add("tools/list: whoami is offered", "whoami" in names, (st, names[:20]))
    st, a = api.mcp(ana.tok, "tools/call", {"name": "whoami", "arguments": {}}, 3)
    C.add("tools/call whoami: runs as the signed-in person", st == 200 and ana.id in str(a), (st, a))
    for p in ([1], "x", 3):
        st, a = api.mcp(ana.tok, "tools/call", p, 4)
        C.add("tools/call with params %r: error -32602" % (p,), ((a or {}).get("error") or {}).get("code") == -32602, (st, a))
    st, a = api.mcp(ana.tok, "tools/call", {"name": "whoami", "arguments": "x"}, 5)
    C.add("arguments that are not an object: refused, nothing runs", "error" in str(a).lower() and ana.id not in str(a), (st, a))
    st, a = api.mcp(ana.tok, "ping", None, 6)
    C.add("ping: answered", (a or {}).get("result") == {}, (st, a))
C.done("mcp serves a signed-in person")

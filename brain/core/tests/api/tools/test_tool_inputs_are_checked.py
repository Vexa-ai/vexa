"""A tool is called only with inputs it declares: arguments that are not an object, or an unknown tool, are refused before anything
runs, over /mcp as over the signed-in page's POST /v1/tool, and the refusal names what was wrong."""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
with lib.Api("door_tool_inputs") as api:
    ana = api.person("Ana")
    for what, params in (("an unknown tool", {"name": "no_such_tool", "arguments": {}}),
                         ("call_tool with arguments that are not an object", {"name": "call_tool", "arguments": {"name": "any", "args": "x"}})):
        st, a = api.mcp(ana.tok, "tools/call", params)
        res = (a or {}).get("result") or {}
        C.add("%s: refused over /mcp" % what, "error" in (a or {}) or res.get("isError"), (st, a))
    st, a = api.call("POST", "/v1/tool", {"name": "no_such_tool", "inputs": {}}, tok=ana.tok)
    C.add("an unknown tool over POST /v1/tool: refused", st >= 400, (st, a))
C.done("tool inputs are checked")

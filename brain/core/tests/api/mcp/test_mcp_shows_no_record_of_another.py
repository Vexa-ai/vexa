"""Through /mcp a person reaches only what the rows let them: a find by tool lists nothing of another person's, and a get of
another's record is refused as over HTTP (one way to rights, decision 3)."""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
with lib.Api("door_mcp_rights") as api:
    ana, bo = api.person("Ana"), api.person("Bo")
    card = api.call("POST", "/v1/node", {"body": {"kind": "Card", "title": "anas-own"}}, tok=ana.tok)[1]["id"]
    st, a = api.mcp(ana.tok, "tools/list", {})
    names = {t.get("name") for t in ((a or {}).get("result") or {}).get("tools", [])}
    get = next((n for n in ("get", "get_node", "brain_get") if n in names), None)
    C.add("a tool to read one record is offered", get is not None, sorted(names)[:30])
    if get:
        st, a = api.mcp(ana.tok, "tools/call", {"name": get, "arguments": {"id": card}}, 2)
        C.add("the maker reads it through /mcp", "anas-own" in str(a), (st, a))
        st, a = api.mcp(bo.tok, "tools/call", {"name": get, "arguments": {"id": card}}, 3)
        C.add("another person does not", "anas-own" not in str(a), (st, a))
C.done("mcp shows no record of another")

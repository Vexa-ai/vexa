"""An address nobody serves is 404 and shows nothing of the server (under /v1 a stranger gets 401 first); a write carrying the person its page was loaded for is refused
409 session_changed when somebody else is signed in, and nothing is written."""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
with lib.Api("door_paths") as api:
    ana, bo = api.person("Ana"), api.person("Bo")
    for p in ("/a/b", "/.env", "/x" * 30, "/v1/nothing-here"):
        st, a = api.call("GET", p, tok=ana.tok)
        C.add("GET %s by a person signed in: 404, no trace" % p[:40], st == 404 and "Traceback" not in str(a), (st, str(a)[:120]))
    st, a = api.call("GET", "/v1/nothing-here")
    C.add("an unknown /v1 address with nobody signed in: 401 before anything is looked up", st == 401, (st, a))
    st, a = api.call("POST", "/v1/node", {"body": {"kind": "Note", "title": "page-of-bo"}, "expect": bo.id}, tok=ana.tok)
    C.add("a write from a page loaded for somebody else: 409 session_changed", st == 409 and (a or {}).get("reason") == "session_changed", (st, a))
    st, a = api.call("POST", "/v1/node", {"body": {"kind": "Note", "title": "page-of-ana"}, "expect": ana.id}, tok=ana.tok)
    C.add("from a page loaded for the same person: written", st == 201, (st, a))
    found = str(api.call("GET", "/v1/find?kind=Note", tok=ana.tok)[1])
    C.add("only that one is there", "page-of-ana" in found and "page-of-bo" not in found, found[:200])
C.done("paths nobody serves")

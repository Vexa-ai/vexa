"""A refusal never shows a person the database: no table, constraint, column, SQL or trace in what comes back.
A refusal the core writes in its own words still says why."""
import json, re, uuid
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

LEAK = re.compile(r"(fkey|_pkey|constraint|violates|relation |column |table |public\.|SELECT|INSERT|psycopg|Traceback|DETAIL|CONTEXT)", re.I)
C = lib.Promises()
with lib.Api("door_no_db_text") as api:
    ana = api.person("Ana")
    mine = api.call("POST", "/v1/node", {"body": {"kind": "Note", "title": "mine"}}, tok=ana.tok)[1]["id"]
    nobody = str(uuid.uuid4())
    for what, path, body in (
            ("a grant from an id nobody made", "/v1/link", {"src": nobody, "dst": mine, "kind": "see"}),
            ("a link to an id nobody made", "/v1/link", {"src": mine, "dst": nobody, "kind": 101}),
            ("a fact on an id nobody made", "/v1/fact", {"node": nobody, "body": {"x": 1}}),
            ("an id that is not an id", "/v1/link", {"src": "not-an-id", "dst": mine, "kind": "see"}),
            ("a link kind out of range", "/v1/link", {"src": mine, "dst": mine, "kind": 70000})):
        st, ans = api.call("POST", path, body, tok=ana.tok)
        C.add("%s: refused, in words without the database" % what, st >= 400 and not LEAK.search(json.dumps(ans)), (st, ans))
    st, ans = api.call("POST", "/v1/link", {"src": mine, "dst": mine, "kind": 5}, tok=ana.tok)
    C.add("a record filed in itself: refused, and the answer says why", st >= 400 and isinstance(ans, dict) and ans.get("error") and not LEAK.search(json.dumps(ans)), (st, ans))
C.done("no database text reaches a caller")

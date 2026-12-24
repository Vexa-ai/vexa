"""No database text reaches a caller (independent run, 21 Nov).

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/request/test_leak.py

Each case provokes an error the database raises itself (a foreign key, a bad uuid, an unknown kind range) and asserts the answer
names no table, constraint, column or SQL. A refusal written by the core (a rule) still reaches the caller in its own words.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, re, sys, uuid

C = client.Checks()
LEAK = re.compile(r"(fkey|_pkey|constraint|violates|relation |column |table |public\.|SELECT|INSERT|psycopg|Traceback|DETAIL|CONTEXT)", re.I)


def person(name):
    pid = str(uuid.uuid4()); tok = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=tok)[0] == 201
    return pid, tok


me, tok = person("Leak tester")
mine = client.call("POST", "/v1/node", {"body": {"kind": "Note", "title": "mine"}}, tok=tok)[1]["id"]
missing = str(uuid.uuid4())
cases = [
    ("a grant from an id that does not exist", "POST", "/v1/link", {"src": missing, "dst": mine, "kind": "see"}),
    ("a link to an id that does not exist", "POST", "/v1/link", {"src": mine, "dst": missing, "kind": 101}),
    ("a fact on an id that does not exist", "POST", "/v1/fact", {"node": missing, "body": {"x": 1}}),
    ("a malformed id", "POST", "/v1/link", {"src": "not-a-uuid", "dst": mine, "kind": "see"}),
    ("a link kind out of range", "POST", "/v1/link", {"src": mine, "dst": mine, "kind": 70000}),
]
for name, m, path, body in cases:
    st, ans = client.call(m, path, body, tok=tok)
    text = json.dumps(ans)
    C.add("%s: answered %s without database text" % (name, st), st >= 400 and not LEAK.search(text), text[:160])
st, ans = client.call("POST", "/v1/link", {"src": mine, "dst": mine, "kind": 5}, tok=tok)   # a cycle: refused by the core's own rule text
C.add("a refusal written by the core still says why (cycle)", st >= 400 and isinstance(ans, dict) and ans.get("error") and not LEAK.search(json.dumps(ans)), ans)
C.done("leak")

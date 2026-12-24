"""A list of Posts ordered by published_at (slice C14, files 33-34). The vouched Type at the operator's
key type:Post declares list_orders ["published_at"], so an ordered walk of Posts answers 200; with no such Type it is 400.
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. .venv/bin/python <this file>
Needs the stand (core/api/stand-up.sh db|api). As the operator it writes one node, a Type at type:Post naming that list order, and
only when that key is empty."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import caller_tokens
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, uuid

C = client.Checks()
OP = keys.OPERATOR
POST_TYPE = {"kind": "Type", "name": "Post", "label": "Post", "list_orders": ["published_at"], "fields": {}, "links": []}
def cred(sub): return caller_tokens.issue(client.key(), sub)
op = cred(OP)
me = str(uuid.uuid4()); mine = cred(me)
assert client.call("POST", "/v1/node", {"id": me, "body": {"kind": "Person", "name": "reader"}}, tok=mine)[0] == 201
st, r = client.call("POST", "/v1/node", {"body": {"kind": "Collection", "name": "posts"}}, tok=mine); assert st == 201, (st, r); coll = r["id"]
for title, at in (("first", "2026-12-01T09:00:00Z"), ("second", "2026-12-02T09:00:00Z"), ("unpublished", None)):
    b = dict({"kind": "Post", "title": title}, **({"published_at": at} if at else {}))
    st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$n", "body": b}, {"op": "link", "src": "$n", "dst": coll, "kind": "in"}]}, tok=mine)
    assert st == 200, (st, r)
WALK = "/v1/walk?node=%s&kind=in&dir=in&type=Post&order=published_at&lim=10" % coll

st0, t0 = client.call("GET", "/v1/node/%s" % keys.key_id(OP, "type:Post"), tok=op)
if st0 == 404:
    st, r = client.call("GET", WALK, tok=mine)
    C.add("before type:Post is there, an ordered walk of Posts is 400", st == 400, (st, r))
    st, r = client.call("POST", "/v1/node", {"key": "type:Post", "body": POST_TYPE}, tok=op)
    C.add("the operator writes a Type at type:Post with that list order", st == 201, (st, r))
else:
    C.add("type:Post is there, with list_orders [published_at]", st0 == 200 and json.loads(t0["body"]).get("list_orders") == ["published_at"], (st0, t0))
st, r = client.call("GET", WALK, tok=mine)
got = [json.loads(x["body"])["title"] for x in r.get("results", [])] if st == 200 else r
C.add("once the vouched Type is there: 200, newest first, the one with no published_at last", st == 200 and got == ["second", "first", "unpublished"], got)
st, r = client.call("GET", WALK.replace("order=published_at", "order=title"), tok=mine)
C.add("an order the Type does not declare is still 400", st == 400, (st, r))
C.done("shapes")

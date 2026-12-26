"""Task bounds, What today's core already gives a hand-made task identity, and what it does not.
A stand-signed ordinary person P (the task) gets one timed `change` link on one test card from the operator. Run on a throwaway stand.
Run: BRAIN_API=... BRAIN_SIGNER_KEY=... python core/tests/api/request/test_task_identity.py
Measured 24 Nov on a build-host stand: 10/10 checks; holes: task grants "all" see 201; its creations are invisible to the operator
and it keeps a lasting change on them."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys, uuid, datetime
c = client.Checks()
st, h = client.call("GET", "/v1/health"); OP = h["operator"]
op = client.token(OP, 900)
# the operator's test card and an unrelated node
st, card = client.call("POST", "/v1/node", {"body": {"kind": "Card", "name": "task bounds test card"}}, op); CARD = card["id"]
st, other = client.call("POST", "/v1/node", {"body": {"kind": "Document", "name": "task bounds unrelated"}}, op); OTHER = other["id"]
# the task person: an ordinary person, self-made (its id is its token's subject)
P = str(uuid.uuid4()); pt = client.token(P, 900)
st, _ = client.call("POST", "/v1/node", {"id": P, "body": {"kind": "Person", "name": "task: task bounds"}}, pt); c.add("task person self-creates its node", st == 201, st)
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
st, r = client.call("POST", "/v1/link", {"src": P, "dst": CARD, "kind": "change", "until": until}, op); c.add("operator grants a timed change on the card", st == 201, (st, r))
st, n = client.call("GET", "/v1/node/" + CARD, tok=pt); c.add("task reads its card", st == 200, st)
st, r = client.call("PUT", "/v1/node/" + CARD, {"body": {"kind": "Card", "name": "task bounds test card (edited by task)"}, "rev": n["rev"]}, pt)
c.add("task edits its card: 200", st == 200, (st, r))
st, r = client.call("POST", "/v1/fact", {"node": CARD, "body": {"kind": "progress", "what": "step 1"}, "source": "task"}, pt); c.add("task adds a fact on its card", st in (200, 201), (st, r))
st, n2 = client.call("GET", "/v1/node/" + CARD, tok=op); c.add("the edit is stamped by = task person", n2.get("by") == P, n2.get("by"))
st, r = client.call("GET", "/v1/node/" + OTHER, tok=pt); c.add("task cannot read an unrelated node (404)", st == 404, st)
st, o = client.call("GET", "/v1/node/" + OTHER, tok=op)
st, r = client.call("PUT", "/v1/node/" + OTHER, {"body": {"kind": "Document", "name": "hijack"}, "rev": o["rev"]}, pt); c.add("task cannot edit an unrelated node", st in (403, 404), st)
# may a task pass on the rights it has?
ALL = "00000000-0000-0000-0000-000000000001"
holes = {}
st, r = client.call("POST", "/v1/link", {"src": ALL, "dst": CARD, "kind": "see"}, pt); holes["task grants «all» see on its card"] = st
st, r = client.call("POST", "/v1/link", {"src": str(uuid.uuid4()), "dst": CARD, "kind": "change"}, pt); holes["task grants change on its card to another identity"] = st
st, r = client.call("DELETE", "/v1/link", {"src": OP, "dst": CARD, "kind": "change"}, pt); holes["task ends the operator's change on its card"] = st
st, mine = client.call("POST", "/v1/node", {"body": {"kind": "Document", "name": "made by task"}}, pt); holes["task creates a node"] = st
if st == 201:
    st2, m = client.call("GET", "/v1/node/" + mine["id"], tok=op); holes["operator can see what the task made"] = st2
    st2, m = client.call("GET", "/v1/node/" + mine["id"], tok=pt); holes["task holds lasting change on what it made"] = [g for g in m.get("grants", []) if g.get("holder") == P]
st, r = client.call("DELETE", "/v1/link", {"src": P, "dst": CARD, "kind": "change"}, op); c.add("operator ends the task's grant", st in (200, 204), st)
st, n3 = client.call("GET", "/v1/node/" + CARD, tok=op)
st, r = client.call("PUT", "/v1/node/" + CARD, {"body": {"kind": "Card", "name": "after end"}, "rev": n3["rev"]}, pt); c.add("after the grant ends, the task's next write is refused", st in (403, 404), st)
print("HOLES (today's core; what rules 2-3 would close):")
for k, v in holes.items(): print("  %-55s %s" % (k, v))
c.done("slice1")

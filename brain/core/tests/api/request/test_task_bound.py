"""Step 23 over HTTP: brain-api passes a task token's signed `bound` to the core as
core.bounded; a task token without a valid bound is 401; a task may not write a consent or press a signed act.
Run against a stand whose core/sql has step 23: BRAIN_API=... BRAIN_SIGNER_KEY=... python core/tests/api/request/test_task_bound.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import caller_tokens
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, json, os, sys, uuid
c = client.Checks()


def task_token(sub, bound, seconds=900, agent="task"):
    """a token as the token tool's task mode signs it: sub, exp, agent "task", bound (ISO time); bound=None leaves it out"""
    d = {"v": 1, "sub": str(sub), "exp": int(datetime.datetime.now().timestamp()) + seconds, "agent": agent}
    if bound is not None: d["bound"] = bound
    p = json.dumps(d, separators=(",", ":")).encode()
    return caller_tokens.b64e(p) + "." + caller_tokens.b64e(client.key().sign(p))


def at(**kw): return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(**kw)).isoformat()


ALL = "00000000-0000-0000-0000-000000000001"
st, h = client.call("GET", "/v1/health"); OP = h["operator"]; op = client.token(OP, 900)
st, card = client.call("POST", "/v1/node", {"body": {"kind": "Card", "name": "task bounds card"}}, op); CARD = card["id"]
P = str(uuid.uuid4()); B = at(hours=1)
st, r = client.call("GET", "/v1/whoami", tok=task_token(P, None)); c.add("task token with no bound: 401", st == 401, (st, r))
st, r = client.call("GET", "/v1/whoami", tok=task_token(P, at(hours=4))); c.add("task token bound over 3 h: 401", st == 401, (st, r))
st, r = client.call("GET", "/v1/whoami", tok=task_token(P, at(minutes=-1))); c.add("task token bound in the past: 401", st == 401, (st, r))
st, r = client.call("GET", "/v1/whoami", tok=task_token(P, "tomorrow")); c.add("task token bound unreadable: 401", st == 401, (st, r))
t = task_token(P, B)
st, r = client.call("POST", "/v1/node", {"id": P, "body": {"kind": "Person", "name": "task: task bounds"}}, t); c.add("bounded task makes its own person node", st == 201, (st, r))
G = at(hours=2)
st, r = client.call("POST", "/v1/link", {"src": P, "dst": CARD, "kind": "change", "until": G}, op); c.add("operator grants a timed change on the card", st == 201, (st, r))
st, n = client.call("GET", "/v1/node/" + CARD, tok=t)
st, r = client.call("PUT", "/v1/node/" + CARD, {"body": {"kind": "Card", "name": "edited by task"}, "rev": n["rev"]}, t); c.add("task edits its card", st == 200, (st, r))
st, n2 = client.call("GET", "/v1/node/" + CARD, tok=op); c.add("stamped by the task", n2.get("by") == P, n2.get("by"))
st, r = client.call("POST", "/v1/link", {"src": ALL, "dst": CARD, "kind": "see"}, t); c.add("task grants «all» see: refused", st == 403, (st, r))
st, r = client.call("POST", "/v1/link", {"src": OP, "dst": CARD, "kind": "see", "until": G}, t); c.add("task grants a person see: refused (B1)", st == 403, (st, r))
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": OP, "dst": CARD, "kind": "see", "until": G}]}, t)
c.add("the same through batch: refused", st == 403, (st, r))
st, m = client.call("POST", "/v1/node", {"body": {"kind": "Note", "name": "made by task"}}, t); c.add("task makes a node", st == 201, (st, m))
if st == 201:
    st, r = client.call("GET", "/v1/node/" + m["id"], tok=op); c.add("the operator sees and owns it", st == 200 and any(g.get("holder") == OP and g.get("until") is None for g in r.get("grants", [])), r)
st, r = client.call("POST", "/v1/fact", {"node": P, "body": {"consent": "member", "group": CARD, "until": G}, "source": "consent"}, t)
c.add("task writes a consent on its own node: refused", st == 403, (st, r))
st, r = client.call("POST", "/v1/sign", {"content": "{}"}, t); c.add("task presses a signed act: refused", st == 403, (st, r))
st, r = client.call("POST", "/v1/vouch", {"node": CARD, "rev": 1}, t); c.add("task vouches: refused (agent)", st == 403, (st, r))
st, r = client.call("POST", "/v1/erase", {"content": "{}"}, t); c.add("task presses erase: refused", st == 403, (st, r))
st, r = client.call("POST", "/v1/fact", {"node": P, "body": {"meter": "x", "use": 1}, "source": "consent"}, t)
c.add("a consent shaped like usage (the batched path): refused", st == 403, (st, r))
# the same person under another agent claim is not bounded: today's rules (the token tool never mints that for a task person)
st, r = client.call("POST", "/v1/link", {"src": OP, "dst": CARD, "kind": "see", "until": G}, task_token(P, None, agent="harness"))
c.add("not a task token: today's rules (a grant to a person 201)", st == 201, (st, r))
st, r = client.call("DELETE", "/v1/link", {"src": P, "dst": CARD, "kind": "change"}, op); c.add("operator ends the task's grant", st in (200, 204), (st, r))
st, n3 = client.call("GET", "/v1/node/" + CARD, tok=op)
st, r = client.call("PUT", "/v1/node/" + CARD, {"body": {"kind": "Card", "name": "late"}, "rev": n3["rev"]}, t); c.add("after the end the task's write is refused", st in (403, 404), (st, r))
c.done("task_bound")

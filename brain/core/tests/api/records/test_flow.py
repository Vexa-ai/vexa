"""One flow over HTTP, through the calls the panel makes: a person signs in, takes the starter setup, creates a note and shares it; the
second person sees it, a third does not.
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_SEED=results/seed.json .venv/bin/python core/tests/api/records/test_flow.py
Needs a seeded stand (core/api/stand-up.sh seed). Tokens come from the dev mock sign-in (/dev/token), as the panel gets them."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import hashlib, json, os, re, sys, uuid

C = client.Checks()
S = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))
# Fresh people for every run (20 Nov): the flow writes (a home group, a taken setup, a note, a share), and running it as the
# seeded Ana/Ben/Cy piled those writes into their spaces run after run (Home showed Starter, Ana's home, Plan for Monday x3).
RUN = uuid.uuid4().hex[:6]
P = {n: str(uuid.uuid4()) for n in ("Ana", "Ben", "Cy")}


def signin(pid):
    st, b = client.call("POST", "/dev/token", {"sub": pid}); return b["token"] if st == 200 else None


# the web face
st, html = client.call("GET", "/panel", raw=True); shf = sorted(set(re.findall(r'(?:src|href)="(/[^"?#]+\.(?:js|css))(?:\?[^"]*)?"', html if st == 200 else "")))
bad = [(f, s2) for f in shf for s2 in [client.call("GET", f, raw=True)[0]] if s2 != 200]
C.add("/panel is the host document web.shell declares: it links host.js and its css, and every file it links loads (%d)" % len(shf),
      st == 200 and "/host.js" in shf and any(f.endswith(".css") for f in shf) and not bad, (st, bad[:3]))
st, idx = client.call("GET", "/v1/bytes/" + S["template_index"], raw=True); idx = json.loads(idx) if st == 200 else {}
C.add("the template index is readable with no token (shared with «all»)", st == 200 and set(idx.get("templates", {})) == {"Person", "Company", "Card", "Document", "Post"})
st, people = client.call("GET", "/dev/people"); C.add("the mock sign-in lists the people (dev stand only)", st == 200 and people.get("dev_stand"))
C.add("the operator's group is not public", client.call("GET", "/v1/bytes/" + S["operator_group"])[0] == 404)
C.add("global's declarations are readable by anyone (in the «global» collection shared with «all»)", client.call("GET", "/v1/bytes/" + S["declarations"][0])[0] == 200)

# 1 Ana signs in
ta, tb, tc = signin(P["Ana"]), signin(P["Ben"]), signin(P["Cy"])
for n, t in (("Ana", ta), ("Ben", tb), ("Cy", tc)):   # each comes in: creates their own person node (the frame's "Come in")
    client.call("POST", "/v1/node", {"id": P[n], "body": {"kind": "Person", "name": "%s (flow %s)" % (n, RUN)}}, tok=t)
st, me = client.call("GET", "/v1/whoami", tok=ta); C.add("Ana is signed in and is a node", st == 200 and me["node"] is not None, me)

# 2 Ana takes the default setup by one press (the frame's "Take the starter setup": one batch)
st, s = client.call("GET", "/v1/node/" + S["setup"], tok=ta); C.add("Ana sees the starter setup", st == 200)
d = json.loads(s["body"])
st, r = client.call("POST", "/v1/batch", {"ops": [
    {"op": "node", "as": "$g", "body": {"kind": "Group", "name": "Ana's home"}},
    {"op": "link", "src": "$g", "dst": "$g", "kind": "see"},
    {"op": "link", "src": P["Ana"], "dst": "$g", "kind": "member"},
    {"op": "node", "as": "$s", "body": {"kind": "Setup", "name": d["name"], "origin": {"id": S["setup"], "rev": s["rev"]}, "declares": d["declares"]}},
    {"op": "link", "src": "$g", "dst": "$s", "kind": "see"}]}, tok=ta)
C.add("one press: home group + member + copy of the setup at its version", st == 200, r)
home = r["results"][0]["id"] if st == 200 else None
st, me = client.call("GET", "/v1/whoami", tok=ta); C.add("Ana is now inside her home group", any(g["id"] == home for g in me["groups"]))
C.add("the taken copy shows in Ana's space with its origin", any((json.loads(x["body"]).get("origin") or {}).get("id") == S["setup"] for x in me["space"] if x["body"].startswith("{")))

# 3 Ana creates a node
st, n = client.call("POST", "/v1/node", {"body": {"kind": "Document", "title": "Plan for Monday", "text": "Ship the working version."}}, tok=ta)
C.add("Ana creates a node", st == 201, n); nid = n.get("id")
C.add("Ben does not see it yet", client.call("GET", "/v1/node/" + nid, tok=tb)[0] == 404)

# 4 Ana shares it with Ben (a see grant from its owner; no joining needed)
st, b = client.call("POST", "/v1/link", {"src": P["Ben"], "dst": nid, "kind": "see"}, tok=ta); C.add("Ana shares it with Ben", st == 201, b)

# 5 Ben sees it; Cy does not, and Cy's answer is the same as for a node that does not exist
st, b = client.call("GET", "/v1/node/" + nid, tok=tb); C.add("Ben sees it", st == 200 and json.loads(b["body"])["title"] == "Plan for Monday", b)
C.add("Ben cannot change it", st == 200 and not b["can_change"])
C.add("Ben cannot edit it (403: he sees it, may not change it)", client.call("PUT", "/v1/node/" + nid, {"body": {"kind": "x"}, "rev": 1}, tok=tb)[0] == 403)
s1, b1 = client.call("GET", "/v1/node/" + nid, tok=tc); s2, b2 = client.call("GET", "/v1/node/00000000-0000-0000-0000-00000000abcd", tok=tc)
C.add("Cy does not see it: 404, the same answer as a missing node", s1 == s2 == 404 and b1["error"] == b2["error"])
C.add("its bytes: Ben gets them, nobody without a token does", client.call("GET", "/v1/bytes/" + nid, tok=tb)[0] == 200 and client.call("GET", "/v1/bytes/" + nid)[0] == 404)

# 6 the page for it: template by kind, served sandboxed
st, t = client.call("GET", "/v1/bytes/" + idx["templates"]["Document"], raw=True)
C.add("the Document template is the real one, byte for byte (sha256 of template:page/Document)", st == 200 and "Document" in idx.get("real", [])
      and hashlib.sha256(t.encode()).hexdigest() == "269a86f66e58d4273329dafc51b66a280bc2c1ac02a484cc0232edb694303de7")
C.add("the template index names no page frame (retired: the declared Shell draws every page in the panel)", "page_frame" not in idx, sorted(idx))
C.done("flow")

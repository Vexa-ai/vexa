"""core/api/step14_test.py · joining gives members and the admin no rights over the person (schema step 14), through REST.

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/api/step14_test.py
(The same cases as core_app with plain SQL are in core/tests/08_hostile.py.)
"""
import datetime, os, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import call, token, Checks
C = Checks()


def person(name):
    pid = str(uuid.uuid4()); tok = token(pid)
    assert call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=tok)[0] == 201
    return pid, tok


def until(s): return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=s)).isoformat()


def consent(pid, tok, grp, s=600):
    return call("POST", "/v1/fact", {"node": pid, "source": "consent", "body": {"consent": "member", "group": grp, "until": until(s)}}, tok=tok)[0]


adm, ta = person("Adm"); pal, tp = person("Pal"); pip, tq = person("Pip")
g = call("POST", "/v1/node", {"body": {"kind": "Group", "name": "team"}}, tok=ta)[1]["id"]
g2 = call("POST", "/v1/node", {"body": {"kind": "Group", "name": "other"}}, tok=ta)[1]["id"]
join = lambda p: call("POST", "/v1/link", {"src": p, "dst": g, "kind": "member"}, tok=ta)
C.add("no consent: the admin cannot add Pip", join(pip)[0] in (403, 404))
C.add("the admin cannot write a consent on Pip's node", call("POST", "/v1/fact", {"node": pip, "source": "consent", "body": {"consent": "member", "group": g, "until": until(600)}}, tok=ta)[0] in (403, 404))
C.add("an expired consent does not admit", consent(pip, tq, g, -5) == 201 and join(pip)[0] in (403, 404))
consent(pal, tp, g); C.add("Pal consents and is added", join(pal)[0] == 201)
consent(pip, tq, g); C.add("Pip consents and is added", join(pip)[0] == 201)
st, n = call("GET", "/v1/node/" + pip, tok=tq)
C.add("Pal (co-member) cannot edit Pip", call("PUT", "/v1/node/" + pip, {"rev": n["rev"], "body": {"kind": "Person", "name": "pwned"}}, tok=tp)[0] in (403, 404))
C.add("the admin cannot edit Pip", call("PUT", "/v1/node/" + pip, {"rev": n["rev"], "body": {"kind": "Person", "name": "pwned"}}, tok=ta)[0] in (403, 404))
C.add("the admin cannot grant itself change on Pip", call("POST", "/v1/link", {"src": adm, "dst": pip, "kind": "change"}, tok=ta)[0] in (403, 404))
C.add("the admin cannot add a fact on Pip", call("POST", "/v1/fact", {"node": pip, "source": "x", "body": {"x": 1}}, tok=ta)[0] in (403, 404))
C.add("the admin cannot put Pip into another group (no consent for it)", call("POST", "/v1/link", {"src": pip, "dst": g2, "kind": "member"}, tok=ta)[0] in (403, 404))
C.add("Pip leaves", call("DELETE", "/v1/link", {"src": pip, "dst": g, "kind": "member"}, tok=tq)[0] == 200)
C.add("the used consent does not re-admit Pip", join(pip)[0] in (403, 404))
C.add("Pip's name is still Pip", call("GET", "/v1/node/" + pip, tok=tq)[1]["body"].find("pwned") < 0)
import json, urllib.request
from client import API
def mcp(tok, name, args):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    req = urllib.request.Request(API + "/mcp", data=json.dumps(msg).encode(), method="POST", headers={"Content-Type": "application/json", "Authorization": "Bearer " + tok})
    return json.loads(urllib.request.urlopen(req).read())["result"].get("isError", False)
# MCP put_link runs S.write([{op: link}]) (core/api/mcp.py:33), i.e. server.op_link, the same route as REST to core_member_add
consent(pip, tq, g)
C.add("MCP put_link: a consent join goes through", mcp(ta, "put_link", {"src": pip, "dst": g, "kind": "member"}) is False)
C.add("MCP put_link: a co-member cannot grant itself change on Pip", mcp(tp, "put_link", {"src": pal, "dst": pip, "kind": "change"}) is True)
C.add("MCP put_node: a co-member cannot edit Pip", mcp(tp, "put_node", {"id": pip, "rev": n["rev"], "body": {"kind": "Person", "name": "pwned"}}) is True)
C.done("step14")

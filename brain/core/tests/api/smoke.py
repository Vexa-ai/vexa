"""smoke.py · every built call of brain-api, over HTTP, against the fixture core-company (shared/stand/fixtures/core-company/README.md).
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/smoke.py
Prints one line per check and "smoke N/N". Writes as fixture people; run it on a stand you do not mind changing."""
import os, sys, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
from core.tests.client import call, token, fid, Checks

C = Checks()
m10, m11, m14, outsider, root = fid(10), fid(11), fid(14), fid(90), fid(1)
company, dept_eng, page = fid(100), fid(110), fid(1100)          # page_10_0 = 1000 + 10*10 + 0
doc01, handbook, public = fid(4101), fid(3000), fid(3001)
T = {k: token(v) for k, v in dict(m10=m10, m11=m11, m14=m14, out=outsider, root=root).items()}

# rules for every call: signed caller, version, hidden = missing
C.add("health answers", call("GET", "/v1/health")[0] == 200)
C.add("no signed statement -> 401", call("GET", "/v1/whoami")[0] == 401)
C.add("forged statement -> 401", call("GET", "/v1/whoami", tok=T["m10"][:-4] + "AAAA")[0] == 401)
C.add("expired statement -> 401", call("GET", "/v1/whoami", tok=token(m10, -5))[0] == 401)
st, b = call("GET", "/v2/whoami", tok=T["m10"]); C.add("another API version -> refused 400", st == 400, b)

# whoami
st, b = call("GET", "/v1/whoami", tok=T["m10"])
C.add("whoami: member 10 is inside engineering and the company", st == 200 and {dept_eng, company} <= {g["id"] for g in b["groups"]}, b)
C.add("whoami: lists the caller's own space", st == 200 and any(x["id"] == page for x in b["space"]))

# get node
st, b = call("GET", "/v1/node/" + page, tok=T["m10"]); C.add("get node: own page, with facts and can_change", st == 200 and b["can_change"] and len(b["facts"]) > 0, b)
s1, b1 = call("GET", "/v1/node/" + page, tok=T["out"]); s2, b2 = call("GET", "/v1/node/" + str(uuid.uuid4()), tok=T["out"])
C.add("get node: hidden answers exactly like missing (404, same shape)", s1 == s2 == 404 and set(b1) == set(b2) and b1["error"] == b2["error"])
C.add("get node: reached through a collection (doc in engineering's folder)", call("GET", "/v1/node/" + doc01, tok=T["m10"])[0] == 200)
C.add("get node: sales reaches it too, two levels up through the company's library", call("GET", "/v1/node/" + doc01, tok=T["m14"])[0] == 200)
C.add("get node: engineering does not reach sales' folder documents", call("GET", "/v1/node/" + fid(4110), tok=T["m10"])[0] == 404)

# put node: create, edit at revision, stale refused, others refused
st, b = call("POST", "/v1/node", {"body": {"kind": "Memo", "title": "smoke"}}, tok=T["m10"]); n = b.get("id")
C.add("put node: create -> 201 with an id and rev 1", st == 201 and b.get("rev") == 1, b)
C.add("put node: the new node is readable by its creator", call("GET", "/v1/node/" + n, tok=T["m10"])[0] == 200)
st, b = call("PUT", "/v1/node/" + n, {"body": {"kind": "Memo", "title": "smoke 2"}, "rev": 1}, tok=T["m10"]); C.add("put node: edit at the revision read -> rev 2", st == 200 and b["rev"] == 2, b)
st, b = call("PUT", "/v1/node/" + n, {"body": {"kind": "Note", "name": "stale"}, "rev": 1}, tok=T["m10"]); C.add("put node: stale edit -> 409", st == 409, b)
C.add("put node: edit with no revision -> 400", call("PUT", "/v1/node/" + n, {"body": "x"}, tok=T["m10"])[0] == 400)
C.add("put node: edit by one who cannot see it -> 404", call("PUT", "/v1/node/" + n, {"body": {"kind": "Note", "name": "x"}, "rev": 2}, tok=T["out"])[0] == 404)

# add fact
st, b = call("POST", "/v1/fact", {"node": n, "body": {"said": "hello"}, "source": "smoke"}, tok=T["m10"]); C.add("add fact -> 201", st == 201, b)
C.add("add fact: on a hidden node -> 404", call("POST", "/v1/fact", {"node": n, "body": {"x": 1}, "source": "smoke"}, tok=T["out"])[0] == 404)
C.add("add fact: source «core» is the database's -> 403", call("POST", "/v1/fact", {"node": n, "body": {"x": 1}, "source": "core"}, tok=T["m10"])[0] == 403)
C.add("add fact: no source -> 400", call("POST", "/v1/fact", {"node": n, "body": {"x": 1}}, tok=T["m10"])[0] == 400)

# put link: share, see, end
C.add("member 11 cannot see the new node yet", call("GET", "/v1/node/" + n, tok=T["m11"])[0] == 404)
st, b = call("POST", "/v1/link", {"src": m11, "dst": n, "kind": "see"}, tok=T["m10"]); C.add("put link: grant see to member 11 -> 201", st == 201, b)
st, b = call("GET", "/v1/node/" + n, tok=T["m11"]); C.add("member 11 now sees it, and cannot change it", st == 200 and not b["can_change"], b)
st, b = call("POST", "/v1/link", {"src": m14, "dst": n, "kind": "see"}, tok=T["m11"]); C.add("put link: member 11 cannot grant others (needs change) -> 403", st == 403, (st, b))
st, b = call("POST", "/v1/link", {"src": m10, "dst": company, "kind": "member"}, tok=T["m10"]); C.add("put link: member link needs change on both ends -> 403", st == 403, b)
C.add("put link: unknown kind -> 400", call("POST", "/v1/link", {"src": m11, "dst": n, "kind": "boss"}, tok=T["m10"])[0] == 400)
C.add("put link: end the grant -> 200", call("DELETE", "/v1/link", {"src": m11, "dst": n, "kind": "see"}, tok=T["m10"])[0] == 200)
C.add("member 11 no longer sees it", call("GET", "/v1/node/" + n, tok=T["m11"])[0] == 404)
st, b = call("DELETE", "/v1/link", {"src": m10, "dst": n, "kind": "change"}, tok=T["m10"]); C.add("put link: ending the last lasting change -> 409", st == 409, b)

# batch: all or none
st, b = call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$a", "body": {"kind": "Memo", "title": "b1"}},
                                         {"op": "fact", "node": "$a", "body": {"n": 1}, "source": "smoke"},
                                         {"op": "link", "src": m11, "dst": "$a", "kind": "see"}]}, tok=T["m10"])
C.add("batch: create + fact + share in one act", st == 200 and len(b["results"]) == 3, b)
bid = b["results"][0]["id"] if st == 200 else None
C.add("batch: its shared node is visible to member 11", bid and call("GET", "/v1/node/" + bid, tok=T["m11"])[0] == 200)
x = str(uuid.uuid4())
st, b = call("POST", "/v1/batch", {"ops": [{"op": "node", "id": x, "body": {"kind": "Note", "name": "doomed"}},
                                         {"op": "link", "src": m10, "dst": company, "kind": "member"}]}, tok=T["m10"])
C.add("batch: one refused op -> nothing happened", st == 403 and call("GET", "/v1/node/" + x, tok=T["m10"])[0] == 404, b)

# count
st, b = call("GET", "/v1/count?node=%s&kind=member&dir=in" % dept_eng, tok=T["m10"]); C.add("count: members of engineering a member can see", st == 200 and b["count"] >= 4, b)
C.add("count: on a hidden node -> 404", call("GET", "/v1/count?node=%s&kind=member" % dept_eng, tok=T["out"])[0] == 404)

# bytes (the slice-c part)
st, b = call("GET", "/v1/bytes/" + public); C.add("get bytes: a node shared with «all», no token -> 200", st == 200, b)
C.add("get bytes: not shared with «all», no token -> 404", call("GET", "/v1/bytes/" + handbook)[0] == 404)
C.add("get bytes: the company's handbook with a member's token -> 200", call("GET", "/v1/bytes/" + handbook, tok=T["m10"])[0] == 200)

# put bytes (test_doors.py has the full set)
import base64 as _b
st, b = call("PUT", "/v1/bytes/" + n, {"content": _b.b64encode(b"smoke bytes").decode(), "content_type": "text/plain", "rev": 2}, tok=T["m10"])
C.add("put bytes: the owner replaces the node's bytes at its revision", st == 200 and b.get("rev") == 3, b)
C.add("put bytes: get bytes returns them", call("GET", "/v1/bytes/" + n, tok=T["m10"]) == (200, "smoke bytes"))
C.add("put bytes: a stranger -> 404", call("PUT", "/v1/bytes/" + n, {"content": "eA==", "rev": 3}, tok=T["out"])[0] == 404)
C.add("sign: a token with no person's signature -> 403", call("POST", "/v1/sign", {"content": "{}", "signer": m10}, tok=T["m10"])[0] == 403)

# a caller who is not a node yet; then becomes one
new = str(uuid.uuid4()); tn = token(new)
st, b = call("POST", "/v1/node", {"body": {"kind": "Note", "name": "x"}}, tok=tn); C.add("a caller with no person node cannot write -> 403", st == 403, b)
st, b = call("POST", "/v1/node", {"id": new, "body": {"kind": "Person", "name": "smoke person"}}, tok=tn); C.add("a person creates their own node (id from identity) -> 201", st == 201, b)

# stream answers (test_stream.py has the full set)
st, b = call("GET", "/v1/stream", tok=T["m10"]); C.add("stream: answers with events and a cursor", st == 200 and "cursor" in b, b)

C.done("smoke")

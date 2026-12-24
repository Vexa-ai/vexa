"""G10 and P-e over HTTP: brain-api reads its web entry points (shell, web map, route map, operator group)
from ONE settings node (seed key operator:settings), so moving the panel or the web map is a write, never a deploy; a settings
revision written by someone outside the group it names is not trusted; the webapp's /api/deployment-version reads the settings
node's version_badge (P-e). Everything it writes it restores.
  BRAIN_API=http://127.0.0.1:<API_PORT> WEBAPP=http://127.0.0.1:<WEBAPP_PORT> BRAIN_SIGNER_KEY=.. .venv/bin/python core/tests/api/server/test_settings_node.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, uuid, urllib.request, urllib.error

C = client.Checks()
ALL = "00000000-0000-0000-0000-000000000001"
API = os.environ.get("BRAIN_API", "http://127.0.0.1:18640"); WEB = os.environ.get("WEBAPP", "http://127.0.0.1:18641")
OP = os.environ.get("BRAIN_OPERATOR") or keys.fid(1); top = client.token(OP)
S = keys.sid("operator:settings")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a, **k): return None


def get(url):
    try:
        r = urllib.request.build_opener(NoRedirect).open(url, timeout=20); return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()


def read(nid, t=top):
    st, n = client.call("GET", "/v1/node/" + nid, tok=t); assert st == 200, (nid, st, n); return n


def edit(nid, body, t=top):
    n = read(nid, top)
    return client.call("POST", "/v1/batch", {"ops": [{"op": "edit", "id": nid, "rev": n["rev"], "body": body}]}, tok=t)


def mapof(nid):
    d = json.loads(read(nid)["body"]); return json.loads(d["content"]) if "content" in d else d


def new(body, t=top):
    st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$n", "body": body}, {"op": "link", "src": ALL, "dst": "$n", "kind": "see"}]}, tok=t)
    assert st == 200, r; return r["results"][0]["id"]


orig = read(S)["body"]; b0 = json.loads(orig); e0 = b0["entry"]
C.add("settings node names three entry points (no shell: /panel is served from the declarations, web.shell; no page frame: retired)", set(e0) == {"paths", "routes", "operator_group"}, e0)
C.add("panel served (from the declared shell)", get(API + "/panel")[0] == 200)
C.add("no page frame door: /api/page-frame is an undeclared /api/ path (404)", get(API + "/api/page-frame")[0] == 404)
C.add("webapp landing served from the settings' web map", get(WEB + "/")[0] == 200)
C.add("P-e: version unset -> 404 (the page keeps its build value)", get(WEB + "/api/deployment-version")[0] == 404)
try:
    # P-e: the version badge is a write
    b = json.loads(orig); b["values"]["version_badge"] = "0.0.0-g10-proof"; assert edit(S, b)[0] == 200
    st, r = get(WEB + "/api/deployment-version")
    C.add("P-e: version_badge write -> /api/deployment-version answers it", st == 200 and json.loads(r) == {"version": "0.0.0-g10-proof"}, (st, r[:80]))

    # G10: move the web map to a new node (a copy plus one new path): one write to settings
    proof = new({"content": "g10 moved web map", "content_type": "text/plain; charset=utf-8"})
    wm = mapof(e0["paths"]); wm2 = dict(wm); wm2["/g10-proof.txt"] = proof
    newmap = new({"content": json.dumps(wm2), "content_type": "application/json"})
    C.add("before the move: /g10-proof.txt is 404", get(WEB + "/g10-proof.txt")[0] == 404)
    b["entry"]["paths"] = newmap; assert edit(S, b)[0] == 200
    st, r = get(WEB + "/g10-proof.txt")
    C.add("G10: web map moved by a write -> the new map serves", st == 200 and r == b"g10 moved web map", (st, r[:60]))
    C.add("G10: the moved map still serves the landing", get(WEB + "/")[0] == 200)

    # hostile: a stranger may not write the settings node at all
    X = str(uuid.uuid4()); tx_ = client.token(X)
    assert client.call("POST", "/v1/node", {"id": X, "body": {"kind": "Person", "name": "Xen (g10 stranger)"}}, tok=tx_)[0] == 201
    st, _ = edit(S, b, tx_)
    C.add("hostile: a stranger's settings write is refused by the core", st in (403, 404), st)
    # hostile: a holder of change on the settings node, outside the group it names, writes it -> the node is not trusted
    assert client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": X, "dst": S, "kind": "change"}]}, tok=top)[0] == 200
    st, _ = edit(S, b, tx_)
    C.add("hostile: an outside change-holder can write the node (core grant)", st == 200, st)
    C.add("hostile: ...and then every entry point 404s or 503s (not trusted)", get(API + "/panel")[0] in (404, 503) and get(WEB + "/g10-proof.txt")[0] == 404
          and get(WEB + "/api/deployment-version")[0] == 404)
    assert edit(S, b)[0] == 200
    client.call("POST", "/v1/batch", {"ops": [{"op": "unlink", "src": X, "dst": S, "kind": "change"}]}, tok=top)
    C.add("an operator rewrite restores trust", get(WEB + "/g10-proof.txt")[0] == 200)
finally:
    st, _ = edit(S, json.loads(orig))
    C.add("restored: settings back to the seed body", st == 200 and json.loads(read(S)["body"]) == json.loads(orig))
    C.add("restored: /g10-proof.txt 404 again, /panel 200", get(WEB + "/g10-proof.txt")[0] == 404 and get(API + "/panel")[0] == 200)
C.done("g10")

"""The real vexa.ai landing page served from nodes to a SIGNED-OUT visitor (no token anywhere below,
except the operator writing one private node for the last check).
  WEBAPP=http://127.0.0.1:18641 BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_SEED=results/seed.json .venv/bin/python core/tests/api/server/test_landing.py
Needs a seeded stand (core/api/stand-up.sh seed) that holds seeds/web/."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, re, sys, urllib.request, urllib.error, uuid

C = client.Checks()
S = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))


WEB = os.environ.get("WEBAPP", "http://127.0.0.1:18641").rstrip("/")   # the operator's webapp origin: the landing's one home


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a): return None


def get(path, base=WEB):
    try:
        with urllib.request.build_opener(NoRedirect).open(urllib.request.Request(base + path), timeout=30) as r: return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e: return e.code, e.headers, e.read()


st, h, b = get("/")
page = b.decode(errors="replace")
C.add("/ with no token -> 200 text/html, the real landing page", st == 200 and h["Content-Type"].startswith("text/html") and "Meeting" in page and "/_next/static/" in page, st)
csps = h.get_all("Content-Security-Policy") or []
C.add("/ on the webapp origin is NOT sandboxed and carries the page node's own CSP", not any("sandbox" in c for c in csps) and any("default-src 'self'" in c for c in csps), csps)
s0, h0, _ = get("/", client.API)
C.add("/ on the panel origin -> 302 to the webapp origin, never a sandboxed copy (the operator wrote it)",
      s0 == 302 and h0["Location"].replace("localhost", "127.0.0.1") == WEB.replace("localhost", "127.0.0.1") + "/", (s0, h0.get("Location")))
assets = sorted(set(re.findall(r'(?:src|href)="(/_next/static/[^"]+)"', page)))
want = {".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}
bad = []
for a in assets:
    s2, h2, b2 = get(a); ext = os.path.splitext(a)[1]
    if s2 != 200 or not h2["Content-Type"].startswith(want.get(ext, "")) or not b2: bad.append((a, s2, h2["Content-Type"]))
C.add("every /_next/static asset the page names loads (%d) with its content type" % len(assets), assets and not bad, bad[:3])
s3, h3, b3 = get("/_next/image?url=%2Fgoogle-meet-logo.png&w=64&q=75")
C.add("an image-optimizer URL the page names maps to the original PNG", s3 == 200 and h3["Content-Type"] == "image/png" and b3[:4] == b"\x89PNG", s3)
s4, _, _ = get("/no/such/page")
C.add("an unmapped path -> 404", s4 == 404, s4)
s5, h5, b5 = get("/panel", client.API)
hj = [f for f in re.findall(r'src="(/[^"?#]*host\.js)(?:\?[^"]*)?"', b5.decode(errors="replace") if s5 == 200 else "")]
C.add("the panel is the declared Shell's host document (web.shell) at /panel: it links host.js, and host.js loads",
      s5 == 200 and len(hj) == 1 and get(hj[0], client.API)[0] == 200, (s5, hj))
# a node NOT shared with "all" stays invisible to a signed-out visitor
nid = str(uuid.uuid4())
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "id": nid, "body": json.dumps({"kind": "Note", "content": "private", "content_type": "text/plain"})}]}, tok=client.token(keys.fid(1)))
s6, _, _ = get("/v1/bytes/" + nid, client.API)
s7, _, _ = get("/v1/bytes/" + S["seeds"]["web:landing:/index.html"], client.API)
C.add("a node not shared with «all» -> 404 to a signed-out visitor (the landing node itself -> 200)", st == 200 and s6 == 404 and s7 == 200, (st, s6, s7))
C.done("landing")

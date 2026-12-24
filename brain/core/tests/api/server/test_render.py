"""The panel's pages RENDER (real Chromium, computed styles only the real stylesheet produces), served from the
installed Shell's declarations (web.shell, brain/packages/1_shell) and nothing else, plus the operator's counters page. "200" does
not pass for "renders" here.
  [CHROMIUM=<chrome binary>] WEBAPP=http://127.0.0.1:18641 BRAIN_API=http://127.0.0.1:18640 .venv/bin/python core/tests/api/server/test_render.py
Needs a seeded stand (stand-seed/load.py, then shared/stand/fixtures/dev-stand/seed.py: Base and the Shell installed as production installs them) with the
webapp origin, and `pip install playwright` (Chromium cached).
Since core 7.6 nothing serves the old seeded shell (shell:paths) or the lifted webapp pages (web:paths): what is checked
here is what the declarations serve."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys, urllib.request, urllib.error
from playwright.sync_api import sync_playwright

C = client.Checks()
WEB = os.environ.get("WEBAPP", "http://127.0.0.1:18641").rstrip("/")
API = os.environ.get("BRAIN_API", "http://127.0.0.1:18640").rstrip("/")
# the browser reaches the panel by name: the server's own origin is http://localhost:<port>, a secure context like any localhost
PANEL = API.replace("127.0.0.1", "localhost")

STYLE = """(sel) => { const e = document.querySelector(sel); let rules = 0;
  for (const s of document.styleSheets) { try { rules += s.cssRules.length } catch (x) {} }
  return { rules, display: e ? getComputedStyle(e).display : null, w: e ? Math.round(e.getBoundingClientRect().width) : 0,
           icons: document.querySelectorAll('svg.shell-icon').length } }"""


def styled(st):   # the Shell's own stylesheets (shell.css, colors.css) loaded and applied: an unstyled sidebar is a bare block
    return st["rules"] > 50 and st["display"] not in (None, "block", "inline") and st["w"] > 0


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a): return None


def raw(url):
    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=30) as r: return r.status, r.headers
    except urllib.error.HTTPError as e: return e.code, e.headers


with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)   # CHROMIUM: reuse a cached build instead of downloading
    sp = br.new_context(viewport={"width": 1500, "height": 900}).new_page()
    # a Shell file (or any page asset) that answered >= 400; /v1/* and /api/* are the Shell's reads (a signed-out 401, a door the
    # stand does not run), not rendering
    shell_bad = []
    sp.on("response", lambda r: shell_bad.append("%s %s" % (r.status, r.url)) if r.status >= 400 and "/v1/" not in r.url and "/api/" not in r.url else None)
    nreq = [0]; sp.on("request", lambda r: nreq.__setitem__(0, nreq[0] + 1))
    NAV = "() => { const n = performance.getEntriesByType('navigation')[0]; return n ? {dcl: Math.round(n.domContentLoadedEventEnd), load: Math.round(n.loadEventEnd)} : null }"
    def timing(label):   # each page's load time and request count, to compare branches (printed, never a check)
        print("TIMING %s nav=%s requests=%d" % (label, sp.evaluate(NAV), nreq[0])); nreq[0] = 0
    IMGS = "() => [...document.images].map(i => ({src: i.getAttribute('src'), w: i.naturalWidth, done: i.complete}))"
    def images_ok():   # the Shell draws its icons inline (svg); any <img> it does draw must load
        sp.wait_for_function("[...document.images].every(i => i.complete)"); im = sp.evaluate(IMGS); return all(i["w"] > 0 for i in im), im

    # THE PANEL SHELL, signed out: the host page (web.shell /panel) sends the browser to sign in, back to /panel after
    sp.goto(PANEL + "/panel", wait_until="load")
    sp.wait_for_url(lambda u: "/api/auth/signin/google?callbackUrl=" in u, timeout=20000)
    C.add("/panel signed out: the Shell sends the browser to sign in, back to /panel after", sp.url.endswith("callbackUrl=/panel"), sp.url)

    # signed in (the stand's mock sign-in): the Shell's frame draws at its own address, styled, its declared files all served
    nreq[0] = 0; sp.goto(PANEL + "/dev/signin"); sp.locator("button").first.click()
    sp.wait_for_selector(".shell-sidebar", timeout=20000); sp.wait_for_load_state("load")
    timing("shell-signed-in")
    C.add("/panel is a secure context (https or localhost): the Shell's crypto.subtle exists", sp.evaluate("() => isSecureContext && !!crypto.subtle"), PANEL)
    st = sp.evaluate(STYLE, ".shell-sidebar"); ok, im = images_ok()
    C.add("/dev/signin -> the Shell's sidebar draws signed in, styled (its stylesheets' rules, a laid-out sidebar, its icons)",
          styled(st) and st["icons"] > 0, st)
    C.add("... every image it draws loaded (naturalWidth > 0)", ok, im)

    # the pages the Shell serves itself: each draws in its frame
    for path, sel, want, label in (("/panel", ".shell-sidebar", "", "the host page at /panel"),
                                   ("/?p=use", ".shell-use", "", "what you use Vexa for"),
                                   ("/?p=settings", ".shell-app-content", "Theme", "Settings")):
        nreq[0] = 0; sp.goto(PANEL + path, wait_until="load")
        sp.wait_for_selector(sel, timeout=20000)
        if want: sp.wait_for_function("(w) => (document.querySelector('.shell-app-content')?.innerText || '').includes(w)", arg=want, timeout=20000)
        timing(path); st = sp.evaluate(STYLE, ".shell-sidebar"); ok, im = images_ok()
        C.add("%s (%s) draws signed in, styled, every image loaded" % (label, path), styled(st) and ok, (st, im))
    C.add("the Shell: no file it serves answered >= 400", not shell_bad, shell_bad[:5])

    # the operator's counters page (core/api/server/counters.py), drawn as the operator; anyone else gets 404 (core/tests/api/server/test_counters.py)
    op = br.new_context(viewport={"width": 1500, "height": 900}, extra_http_headers={"Authorization": "Bearer " + client.token(keys.fid(1))}).new_page()
    rs = op.goto(API + "/ops/counters", wait_until="load")
    cells = op.evaluate("() => ({h1: document.querySelector('h1')?.innerText, calls: document.querySelectorAll('#calls tr').length, "
                        "db: document.querySelectorAll('#db tr').length, w: document.querySelector('#calls')?.getBoundingClientRect().width})")
    C.add("/ops/counters renders for the operator: heading, a calls table with rows, the state-db table", rs.status == 200 and cells["h1"] == "Counters"
          and cells["calls"] > 1 and cells["db"] == 5 and (cells["w"] or 0) > 0, (rs.status, cells))
    br.close()

s2, h2 = raw(WEB + "/panel")
C.add("the webapp origin never serves /panel: 308 -> the panel origin", s2 == 308 and h2.get("Location", "").endswith(":%s/panel" % API.rsplit(":", 1)[-1]), (s2, h2.get("Location")))
C.done("render")

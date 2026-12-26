"""The room of a person's page: the same empty document at every page's address, at a host of another site than the panel's, and nothing
else there. Offline: no database is asked, which is one of the things shown.
  python3 core/tests/api/server/test_page_room.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)
os.environ["BRAIN_PAGES_HOST"] = "pages.example.net"
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")

import http.client
import threading
from http.server import ThreadingHTTPServer

from core.api.records import settings
from core.api.server import sites
from core.api.server import web_paths
from core.api.server import web_site
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = client.Checks(); PANEL = "https://brain.example.org"; ONE, TWO = "0" * 31 + "1", "0" * 31 + "2"
settings.PANEL_ORIGIN = PANEL; settings.declared = lambda: {}; settings.seed = lambda: {}
server = ThreadingHTTPServer(("127.0.0.1", 0), web_site.W); threading.Thread(target=server.serve_forever, daemon=True).start()


def ask(host, path="/", method="GET"):
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10); c.request(method, path, headers={"Host": host, "Cookie": "vx_dev_session=x"}); r = c.getresponse()
    out = r.status, r.read().decode(), {k.lower(): v for k, v in r.getheaders()}; c.close(); return out


st, text, head = ask(ONE + ".pages.example.net"); rules = head.get("content-security-policy", "")
C.add("a page's address answers the room", st == 200 and "navigate" in text and head["content-type"].startswith("text/html"), (st, text[:80]))
C.add("every address answers the same bytes: nobody learns which pages there are", ask(TWO + ".pages.example.net")[1] == text)
C.add("it may load and fetch nothing", all(x in rules for x in ("default-src 'none'", "connect-src 'none'", "frame-src 'none'", "form-action 'none'")), rules)
C.add("only the panel may frame it, and fill it", "frame-ancestors " + PANEL in rules and '"%s"' % PANEL in text, rules)
C.add("the guard calls nothing that the page could have put its own function in the place of", "function (e) { apply(no, e, []); apply(stop, e, []) }" in text and text.index("Event.prototype.preventDefault") < text.index("document.write"), text)
C.add("it sets no cookie", "set-cookie" not in head, head)
for path in ("/panel", "/v1/whoami", "/mcp", "/api/x", "/dev/signin", "/.well-known/vexa-host", "/index.html"):
    C.add("nothing else is there: " + path, ask(ONE + ".pages.example.net", path)[0] == 404)
C.add("it is only read", ask(ONE + ".pages.example.net", method="POST")[0] == 405)
for host in ("pages.example.net", "x.pages.example.net", ONE + ".x.pages.example.net", ONE.upper()[:31] + "G.pages.example.net", ONE + ".pages.example.net.evil.example", ONE + "pages.example.net"):
    C.add("no page's address: " + host, not web_paths.page_host(host))
C.add("the panel may frame the addresses of pages", "https://*.pages.example.net" in sites.Sites.SHELL_CSP, sites.Sites.SHELL_CSP)


def starts(pages, panel):
    try: web_paths.pages_apart(pages, panel); return True
    except SystemExit: return False


C.add("a host of another site starts", starts("pages.example.net", PANEL)); C.add("none at all starts", starts("", PANEL))
C.add("a host of the panel's own site does not", not starts("pages.example.org", PANEL)); C.add("nor one that is no name", not starts("https://pages.example.net/", PANEL))
C.done("page_room_test")

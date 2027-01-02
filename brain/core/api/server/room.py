"""The empty room a page of a person is shown in, at an address of its own.

A page of a person is HTML with a script of its own, written by anyone. In a frame without an address the browser gives nobody a way to forbid it to
leave, and by leaving, to a name made of the words of a Node, it can tell a stranger what it read. At an address of its own it can be forbidden:
before the page goes anywhere the browser asks the room, by the event `navigate`, and the answer is always no.

  - The room reads nothing and knows no page: every address answers the same, so nobody learns here which pages there are.
  - Only the panel can put it in a frame, and only the panel's first message fills it.
  - The page in it may load nothing and ask nobody: these rules are headers, which it cannot take back. Two ways out that no rule of today's browsers
    closes, WebRTC and a connection that a <link> opens ahead, the panel takes out of the page before it hands it over.
  - Each page has an address of its own, so none reaches what another keeps.
"""

import json
import re

from core.api.request import outside
from core.api.request.forms import Page

ROOM_RULES = ("default-src 'none'", "script-src 'unsafe-inline'", "style-src 'unsafe-inline'", "img-src data: blob:", "font-src data:", "connect-src 'none'",
              "frame-src 'none'", "worker-src 'none'", "form-action 'none'", "base-uri 'none'")

# The guard stands on `navigation`, which outlives document.open. What it calls is taken before the page has run: a page may put its own function
# in the place of any of the browser's, and the guard would then ask the page. A browser without `navigation` stays empty and says so.
ROOM = """<!doctype html><meta charset="utf-8"><title>Page</title><script>
(function (panel) {
  var stay = window.navigation, filled = false, apply = Reflect.apply, no = Event.prototype.preventDefault, stop = Event.prototype.stopImmediatePropagation;
  if (!stay) return parent.postMessage({ room: "no_guard" }, panel);
  stay.addEventListener("navigate", function (e) { apply(no, e, []); apply(stop, e, []) }, { capture: true });
  addEventListener("message", function fill(e) {
    if (filled || e.origin !== panel || e.source !== parent || !e.data || typeof e.data.page !== "string") return;
    filled = true;
    document.open(); document.write(e.data.page); document.close();
  });
  parent.postMessage({ room: "ready" }, panel);
})(%s)
</script>"""


def room(asked):
    """* The room, the same for every page: the panel, which reads as the person who looks, puts the page into it."""
    panel = outside.outside().settings["panel_origin"]
    return Page((ROOM % json.dumps(panel).replace("<", "\\u003c")).encode(), "text/html; charset=utf-8", headers={
        "Content-Security-Policy": "; ".join((*ROOM_RULES, "frame-ancestors " + panel)), "Referrer-Policy": "no-referrer", "X-DNS-Prefetch-Control": "off",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), display-capture=(), clipboard-read=()", "Cache-Control": "public, max-age=300"})


def is_room(host: str) -> bool:
    """Is this the address of a page: its id, 32 signs, before the host of pages."""
    pages = outside.outside().settings["pages_host"]
    label, _, rest = host.partition(".")
    return bool(pages) and rest == pages and re.fullmatch(r"[0-9a-f]{32}", label) is not None

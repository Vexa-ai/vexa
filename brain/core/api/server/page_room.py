"""The room a person's page is shown in: a small document at the page's own address, which the panel fills.

A page is HTML with its own script, written by anyone. In a frame with no address the browser gives a script no way to forbid the page to leave,
and by leaving, to a name made of a record's words, a page can tell a stranger what it read. At an address of its own it can be forbidden:
the browser asks the room before the page goes anywhere (the `navigate` event), and the answer is always no.

What the room holds to:
  - it reads nothing and knows no page: every address answers the same bytes, so nobody learns here which pages there are
  - only the panel can put it in a frame (frame-ancestors) and only the panel's first message fills it
  - the page in it may load nothing and fetch nothing: every rule is a header, which the page cannot take back. Two ways out no rule of today's
    browsers closes, WebRTC and a connection that a <link> opens ahead: the panel takes both from the page, in the document it hands over
  - each page has an address of its own, so no page reaches another's storage"""

import json

RULES = ("default-src 'none'", "script-src 'unsafe-inline'", "style-src 'unsafe-inline'", "img-src data: blob:", "font-src data:", "connect-src 'none'",
         "frame-src 'none'", "worker-src 'none'", "form-action 'none'", "base-uri 'none'")

# The guard stands on `navigation`, which outlives document.open. What it calls is taken before the page has run: a page may put its own function
# in the place of any of the browser's, and the guard would then ask the page. The message carries the whole document as the panel made it. A browser
# without `navigation` stays empty and says so: there a page would be shown with a way out.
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


def headers(panel):
    return [("Content-Security-Policy", "; ".join(RULES + ("frame-ancestors " + panel,))), ("Referrer-Policy", "no-referrer"), ("X-DNS-Prefetch-Control", "off"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), display-capture=(), clipboard-read=()"), ("Cache-Control", "public, max-age=300")]


def document(panel): return ROOM % json.dumps(panel).replace("<", "\\u003c")

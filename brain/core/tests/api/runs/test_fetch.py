"""fetch_url and keep_file_from (core/api/runs/open_web.py, worker.fetched) with no network: the loc guard over a table of
locations, redirects and the size cap against a local fixture server (the transport swapped for a plain connection to it, the
resolver for a public answer), the HTML parse over a fixture, the kept file's checks, and the worker's two steps over fakes."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import forms
from core.api.language import values
from core.api.runs import open_web
from core.api.runs import outcomes
from core.api.runs import step_kinds
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import time, base64, http.client, http.server, io, os, socket, sys, threading, types

ok = [True]
def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

# 1. the guard: every range that is not the open internet
for ip, want in (("8.8.8.8", True), ("1.1.1.1", True), ("2606:4700:4700::1111", True),
                 ("127.0.0.1", False), ("10.0.0.5", False), ("172.16.3.4", False), ("192.168.1.1", False), ("169.254.169.254", False),
                 ("100.64.0.1", False), ("0.0.0.0", False), ("224.0.0.1", False), ("255.255.255.255", False), ("198.18.0.1", False),
                 ("::1", False), ("fe80::1", False), ("fd00::1", False), ("fc00::1", False), ("::ffff:127.0.0.1", False),
                 ("::ffff:169.254.169.254", False), ("::", False), ("2001:db8::1", False), ("64:ff9b::a9fe:a9fe", False),
                 ("2002:7f00:1::", False), ("fec0::1", False), ("not-an-ip", False)):
    check("public(%s) is %s" % (ip, want), open_web.public(ip) is want)

real_resolve, real_get = open_web._resolve, open_web._get
DNS = {"open.example": ["93.184.216.34"], "inside.example": ["10.1.2.3"], "mixed.example": ["93.184.216.34", "127.0.0.1"],
       "meta.example": ["169.254.169.254"], "v6.example": ["::1"]}
open_web._resolve = lambda host: DNS[host] if host in DNS else (_ for _ in ()).throw(socket.gaierror("no such host"))
for addr, why in (("http://open.example/", "https only"), ("ftp://open.example/", "https only"), ("https://u:p@open.example/", "no user"),
                  ("https://open.example:8443/", "port 443"), ("https://inside.example/", "not public"), ("https://mixed.example/", "not public"),
                  ("https://meta.example/", "not public"), ("https://v6.example/", "not public"), ("https://127.0.0.1/", "not public"),
                  ("https://[::1]/", "not public"), ("https://169.254.169.254/latest", "not public"), ("https://nowhere.example/", "does not resolve")):
    try: open_web.check(addr); got = "taken"
    except open_web.Blocked as e: got = str(e)
    check("guard refuses %s (%s)" % (addr, why), why in got, got)
check("guard lets a public host through: the checked loc is the one connected to", open_web.check("https://open.example/a?b=1") == ("open.example", "93.184.216.34", "/a?b=1"))

# 2. a local fixture server, reached through a swapped transport (the guard still runs on every hop's host)
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
HTML = b"""<!doctype html><html><head><title> A  Title </title><meta name="about" content="Words here">
<meta property="og:image" content="/i/og.png"><meta property="og:image" content="/second.png"><link rel="icon" href="/favicon.ico" sizes="32x32">
<link rel="apple-touch-icon" href="https://cdn.example/touch.png" sizes="180x180"><script type="application/ld+json">{"@type": "Thing", "name": "N", "sameAs": ["https://x.example/n"]}</script>
<script type="application/ld+json">{broken</script></head><body><meta name="late" content="no"><a href="/about">a</a><a href="https://other.example/p">b</a>
<a href="/about">again</a><a href="mailto:a@b.example">m</a><a href="javascript:void(0)">j</a></body></html>"""
ROUTES = {"/doc": (200, "text/html; charset=utf-8", HTML), "/png": (200, "image/png", PNG), "/fake-png": (200, "image/png", b"<html>no</html>"),
          "/big": (200, "application/octet-stream", b"x" * (open_web.MAX_BYTES + 10)), "/big-unsaid": (200, "application/octet-stream", b"y" * (open_web.MAX_BYTES + 10)), "/r1": (302, "https://open.example/doc", b""),
          "/r3": (302, "https://open.example/r2", b""), "/r2": (302, "https://open.example/r1", b""), "/to-inside": (302, "https://inside.example/x", b""),
          "/to-http": (301, "http://open.example/doc", b""), "/html-type": (200, "text/html", b"<p>x</p>"), "/trickle": (200, "text/plain", b"z" * 40), "/trickle-head": (200, "text/plain", b"z")}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s):
        st, ct, body = ROUTES.get(s.path.split("?")[0], (404, "text/plain", b"none"))
        if s.path == "/trickle-head":   # the status line, then one header byte at a time
            try:
                s.wfile.write(b"HTTP/1.1 200 OK\r\n"); s.wfile.flush()
                for ch in b"X-Slow: " + b"a" * 40: s.wfile.write(bytes([ch])); s.wfile.flush(); time.sleep(0.1)
            except (ConnectionError, BrokenPipeError, OSError): pass
            return
        s.send_response(st)
        if 300 <= st < 400: s.send_header("Location", ct)
        else: s.send_header("Content-Type", ct)
        if s.path != "/big-unsaid": s.send_header("Content-Length", str(len(body)))   # unsaid: the cap is on what is read, not on what is said
        s.end_headers()
        try:
            if s.path == "/trickle":   # a byte at a time, slower than the deadline allows in all
                for i in range(len(body)): s.wfile.write(body[i:i + 1]); s.wfile.flush(); time.sleep(0.1)
            else: s.wfile.write(body)
        except (ConnectionError, BrokenPipeError): pass
        HEADERS.append(dict(s.headers))
    def log_message(s, *a): pass
HEADERS = []
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
HOPS = []
def local_get(ip, host, target, timeout, socks):
    HOPS.append((ip, host, target))
    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=timeout); c.request("GET", target, headers={"Host": host, "User-Agent": open_web.AGENT}); socks.append(c.sock)
    r = c.getresponse(); return r.status, {k.lower(): v for k, v in r.getheaders()}, r
open_web._get = local_get

a = open_web.fetch_url("https://open.example/doc")
h = a.get("head", {})
check("fetch: final, status, content type, bytes", a["final"] == "https://open.example/doc" and a["status"] == 200 and a["content_type"] == "text/html" and a["bytes"] == len(HTML), a)
check("parse: the title, its spaces folded", h.get("title") == "A Title", h.get("title"))
check("parse: meta by name or property, the first of each, keys folded", h["meta"] == {"about": "Words here", "og_image": "/i/og.png"}, h["meta"])
check("parse: link rel -> the first href, absolute; links keep rel, sizes and type", h["link"] == {"icon": "https://open.example/favicon.ico", "apple_touch_icon": "https://cdn.example/touch.png"}
      and h["links"][0] == {"rel": "icon", "href": "https://open.example/favicon.ico", "sizes": "32x32"}, h)
check("parse: each ld+json block as JSON, a broken one left out", h["ld_json"] == [{"@type": "Thing", "name": "N", "sameAs": ["https://x.example/n"]}], h["ld_json"])
check("parse: anchors absolute, in order, distinct, http(s) only", a["anchors"] == ["https://open.example/about", "https://other.example/p"], a["anchors"])
check("parse: a meta after the head is not the head's", "late" not in h["meta"])
check("deterministic: the same bytes, the same answer", open_web.fetch_url("https://open.example/doc") == a)
check("no cookie, no key: the request carries only the fixed headers", all("Cookie" not in x and "Authorization" not in x for x in HEADERS) and HEADERS[-1].get("User-Agent") == open_web.AGENT)
HOPS.clear(); a = open_web.fetch_url("https://open.example/r1")
check("a redirect is followed and guarded again", a["final"] == "https://open.example/doc" and len(HOPS) == 2 and all(x[0] == "93.184.216.34" for x in HOPS), HOPS)
check("two redirects are the most", open_web.fetch_url("https://open.example/r2")["final"] == "https://open.example/doc")
for addr, why in (("https://open.example/r3", "more than 2 redirects"), ("https://open.example/to-inside", "not public"),
                  ("https://open.example/to-http", "https only"), ("https://open.example/big", "larger than"), ("https://open.example/big-unsaid", "larger than")):
    try: open_web.fetch_url(addr); got = "taken"
    except open_web.Blocked as e: got = str(e)
    check("%s: %s" % (addr, why), why in got, got)
for path, what in (("/trickle", "its body"), ("/trickle-head", "its headers")):
    open_web.DEADLINE, t0 = 1.0, time.monotonic()
    try: open_web.get("https://open.example" + path); got = "taken"
    except open_web.Blocked as e: got = str(e)
    open_web.DEADLINE = 20.0
    check("a server that trickles %s is cut at the deadline (one total for the fetch, not a wait per read)" % what, "too slow" in got and time.monotonic() - t0 < 2.5, (got, round(time.monotonic() - t0, 2)))
check("an IPv6 literal goes in the Host header in brackets", open_web.host_header("2001:4860::8888") == "[2001:4860::8888]" and open_web.host_header("open.example") == "open.example")

# 3. keep: the type allowed, the bytes agreeing with it, the size
k = open_web.keep("https://open.example/png", open_web.KEEP_DEFAULT, None)
check("keep: a png kept as base64 with its type", k["content_type"] == "image/png" and base64.b64decode(k["content"]) == PNG and k["bytes"] == len(PNG), k)
for addr, types_, why in (("https://open.example/fake-png", open_web.KEEP_DEFAULT, "are not image/png"), ("https://open.example/html-type", open_web.KEEP_DEFAULT, "not one the step keeps"),
                          ("https://open.example/png", ("image/jpeg",), "not one the step keeps"), ("https://open.example/nope", open_web.KEEP_DEFAULT, "answered 404")):
    try: open_web.keep(addr, types_, None); got = "taken"
    except open_web.Blocked as e: got = str(e)
    check("keep refuses %s: %s" % (addr, why), why in got, got)
check("size_of: png and gif headers", open_web.size_of("image/png", PNG) == (1, 1) and open_web.size_of("image/gif", b"GIF89a\x40\x01\xf0\x00") == (320, 240))
try:
    from PIL import Image
    im = Image.new("RGB", (400, 200), (10, 20, 30)); b = io.BytesIO(); im.save(b, "PNG"); big = b.getvalue()
    sm = open_web.shrunk("image/png", big, 100)
    check("max_px: a 400x200 png shrunk to 100x50, the same format, the same bytes each time", open_web.size_of("image/png", sm) == (100, 50) and open_web.shrunk("image/png", big, 100) == sm)
    check("max_px: an image within it is kept as it came", open_web.shrunk("image/png", PNG, 100) == PNG)
except ImportError:
    print("SKIP max_px scaling: no image library here")
def png_header(w, h): return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"\x00" * 4
for b_, why in ((png_header(50000, 50000), "more than %d pixels" % open_web.MAX_PIXELS), (b"\x89PNG\r\n\x1a\n\x00", "cannot be read from its header")):
    try: open_web.shrunk("image/png", b_, 100); got = "taken"
    except open_web.Blocked as e: got = str(e)
    check("max_px refuses before decoding: %s" % why, why in got, got)
try:
    from PIL import Image
    open_web.shrunk("image/png", big, 100)
    check("max_px: the image library's own pixel cap is the same one", Image.MAX_IMAGE_PIXELS == open_web.MAX_PIXELS)
    for fmt, kw in (("WEBP", {"lossless": True}), ("WEBP", {"quality": 80})):
        b = io.BytesIO(); Image.new("RGB", (321, 123)).save(b, fmt, **kw)
        check("size_of: webp %s header" % kw, open_web.size_of("image/webp", b.getvalue()) == (321, 123), open_web.size_of("image/webp", b.getvalue()))
    for b_ in (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (400).to_bytes(4, "big") + (300).to_bytes(4, "big") + b"junk" * 8,):
        try: open_web.shrunk("image/png", b_, 100); got = "taken"
        except open_web.Blocked as e: got = str(e)
        check("max_px: bytes the image library cannot read fail the step cleanly", "cannot be read" in got, got)
    b = io.BytesIO(); Image.new("RGB", (800, 400), (200, 10, 10)).save(b, "JPEG"); sm = open_web.shrunk("image/jpeg", b.getvalue(), 100)
    check("max_px: a jpeg shrunk (read smaller, then thumbnail) to 100x50", open_web.size_of("image/jpeg", sm) == (100, 50), open_web.size_of("image/jpeg", sm))
except ImportError: pass
real_pil, open_web._Image = open_web._Image, None
try: open_web.shrunk("image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + (500).to_bytes(4, "big") + (500).to_bytes(4, "big"), 100); got = "taken"
except open_web.Blocked as e: got = str(e)
check("max_px with no image library: a larger image is refused, not kept larger", "no image library" in got, got)
check("max_px with no image library: a smaller one is kept", open_web.shrunk("image/png", PNG, 100) == PNG)
open_web._Image = real_pil

# 4. the checker (automation.v1)
def bad(step):
    try: language_check._step(step, "step"); return None
    except forms.Bad as e: return str(e)
C = "33333333-3333-4333-8333-333333333333"
check("checker: fetch_url of a literal https loc or a copy", bad({"action": "fetch_url", "url": "https://a.example/"}) is None and bad({"action": "fetch_url", "url": {"copy": "record.site"}}) is None)
check("checker: http, spaces and extra keys refused", all(bad(x) for x in ({"action": "fetch_url", "url": "http://a.example/"}, {"action": "fetch_url", "url": "https://a b/"},
                                                                         {"action": "fetch_url", "url": "https://a.example/", "method": "POST"})))
kf = {"action": "keep_file_from", "url": "https://a.example/a.png", "in": C, "key": "k1", "body": {"kind": "Kept"}}
check("checker: keep_file_from as create, with types and max_px", bad(kf) is None and bad(dict(kf, types=["image/png"], max_px=176)) is None)
check("checker: keep_file_from refuses a body with content, an unknown type, max_px out of range, no kind",
      all(bad(x) for x in (dict(kf, body={"kind": "Kept", "content": "x"}), dict(kf, types=["text/html"]), dict(kf, max_px=5), dict(kf, body={"name": "x"}))))

# 5. the worker's two steps over fakes
facts = []
class Fail(Exception):
    def __init__(s, status): s.status = status
stand_in(types.SimpleNamespace(Fail=Fail, seedkeys=types.SimpleNamespace(key_id=lambda op, k: "key:" + k)))
step_kinds.resolve = lambda t, ctx, op: t
step_kinds.act = lambda caller, ops, cause=None, pre=None: facts.append((caller, ops)) or [{"id": "new-node"}]
s = object.__new__(worker.Worker); s.op, s.wid = "op", "wid"
s.wrote = lambda ctx, cause, aid, node, what: cause
ctx = {"record": {"site": "https://open.example/doc"}, "_raw": {"key": "k1"}}
s.fetched(0, {"action": "fetch_url", "url": {"copy": "record.site"}}, ctx, {"run_as": "me"}, "aut", "item", {}, "me")
check("worker fetch_url: its answer is answer.*, nothing written", ctx["answer"]["head"]["title"] == "A Title" and not facts, ctx.get("answer", {}).get("head"))
check("worker: a later step copies from it", values.value({"copy": "answer.head.link.apple_touch_icon"}, ctx) == (True, "https://cdn.example/touch.png"))
s.fetched(1, dict(kf, url="https://open.example/png", body={"kind": "Kept", "name": {"copy": "answer.head.title"}}), ctx, {"run_as": "me"}, "aut", "item", {}, "me")
w = facts[-1][1]
check("worker keep_file_from: one node as run_as, its body with content, encoding and type, filed in", facts[-1][0] == "me" and w[0]["body"]["kind"] == "Kept"
      and w[0]["body"]["name"] == "A Title" and base64.b64decode(w[0]["body"]["content"]) == PNG and w[0]["body"]["encoding"] == "base64"
      and w[0]["body"]["content_type"] == "image/png" and w[1] == {"op": "link", "src": "n", "dst": C, "kind": "in"}, w)
check("worker keep_file_from: answer.* says the node and what was kept", ctx["answer"] == {"id": "new-node", "final": "https://open.example/png", "content_type": "image/png", "bytes": len(PNG)}, ctx["answer"])
try: s.fetched(2, {"action": "fetch_url", "url": "https://inside.example/"}, ctx, {"run_as": "me"}, "aut", "item", {}, "me"); got = "taken"
except outcomes.Failed as e: got = str(e)
check("worker: the guard's no fails the step (a failed run, with its reason)", got.startswith("fetch: ") and "not public" in got, got)

srv.shutdown(); open_web._resolve, open_web._get = real_resolve, real_get
print("ALL PASS" if ok[0] else "SOME FAILED"); sys.exit(0 if ok[0] else 1)

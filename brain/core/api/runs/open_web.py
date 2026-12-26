"""The one guard on the open web: read only, and never an address that is not public.

  fetch_url       GET one https address -> {final, status, content_type, bytes, head?, anchors?}. For text/html, the parsed <head>:
                  title, meta (name or property -> content, the first of each), link (rel -> the first href, absolute), links
                  (every <link> as {rel, href, sizes, type}), ld_json (each application/ld+json block, parsed, as JSON); and anchors
                  (every <a href> in the document, absolute, in order, distinct, at most ANCHORS). Keys of meta and link are folded
                  to [a-z0-9_] (og:image -> og_image), so a step can copy them (answer.head.meta.og_image). Nothing is interpreted.
  keep_file_from  the same GET, kept as a node whose bytes the API serves (content base64, encoding, content_type): only a content
                  type the step allows (KEEP_TYPES at most) whose first bytes agree with it. An image larger than max_px a side is
                  shrunk when the process has an image library, else refused.

The guard, on every hop: https only, port 443, no user or password. The host is resolved here, and every address it resolves to must be
public: no private, loopback, link-local, multicast, reserved, unspecified, shared or metadata range, in v4 or v6, mapped v4 included. The
connection goes to the address that was checked, with no second lookup, and the certificate is checked for the host. GET only; at most
REDIRECTS redirects, each guarded again; at most MAX_BYTES read; TIMEOUT seconds a socket wait and DEADLINE seconds the whole fetch, every
hop, headers and body. No cookie, no key, no credential of any kind, one fixed User-Agent. The same bytes give the same answer."""

import base64
import html.parser
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse

from core.api import ports
from core.api.request import public_address

MAX_BYTES = 1 << 20
REDIRECTS = 2
TIMEOUT = 10.0
DEADLINE = 20.0
CHUNK = 1 << 16
MAX_PIXELS = 40_000_000   # an image is decoded only when its header says at most this many pixels
try:   # the image library, when this process has one: its own pixel cap set once, here, to the same number
    from PIL import Image as _Image
    _Image.MAX_IMAGE_PIXELS = MAX_PIXELS
except ImportError: _Image = None
ANCHORS = 200
AGENT = "Mozilla/5.0 (compatible; fetch/1.0)"
KEEP_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif", "image/x-icon", "application/pdf", "text/plain")
KEEP_DEFAULT = ("image/png", "image/jpeg", "image/webp", "image/gif")


class Blocked(Exception):
    """the guard or a limit said no: the step fails with this reason"""


def public(ip):
    """True only for an address on the open internet (core/api/request/public_address.py)."""
    return public_address.public(ip)


def _resolve(host):
    """Every address the host resolves to; check() refuses when any one is not public."""
    return ports.wired().open_web.addresses(host)


def host_header(host):
    """the Host header: an IPv6 literal in brackets"""
    return "[%s]" % host if ":" in host else host


def _get(ip, host, target, timeout, socks):
    """One GET to the checked address, with TLS for the host -> (status, {header: value} lower-cased, a reader with read1(n)). The socket
    goes into socks, which get() shuts at its deadline, the header phase included."""
    headers = {"Host": host_header(host), "User-Agent": AGENT, "Accept": "*/*", "Accept-Encoding": "identity"}
    return ports.wired().open_web.get(ip, host, target, headers, timeout, socks)


def _cut(socks):
    """The deadline: every socket of the fetch is shut, so a read that only trickles returns at once."""
    for s in socks:
        try: s.shutdown(socket.SHUT_RDWR)
        except OSError: pass


def check(loc):
    """-> (host, the checked address, target) of a guarded https address, or Blocked."""
    if not isinstance(loc, str) or len(loc) > 2000: raise Blocked("the loc is not text of at most 2000")
    u = urllib.parse.urlsplit(loc.strip())
    if u.scheme != "https": raise Blocked("https only")
    if u.username or u.password: raise Blocked("no user or password in the loc")
    if u.port not in (None, 443): raise Blocked("port 443 only")
    host = (u.hostname or "").rstrip(".")
    if not host: raise Blocked("no host")
    try: ipaddress.ip_address(host); literal = True
    except ValueError: literal = False
    ips = [host] if literal else []
    if not literal:
        try: ips = _resolve(host)
        except (OSError, UnicodeError) as e: raise Blocked("the host does not resolve (%s)" % type(e).__name__) from e
    if not ips or not all(public(i) for i in ips): raise Blocked("the host resolves to an loc that is not public")
    return host, ips[0], (u.path or "/") + ("?" + u.query if u.query else "")


def get(loc):
    """the guarded GET, redirects followed (each guarded): -> {final, status, content_type, body (bytes)}"""
    end, socks = time.monotonic() + DEADLINE, []
    timer = threading.Timer(DEADLINE, _cut, (socks,)); timer.daemon = True; timer.start()
    try: return _hops(loc, end, socks)
    finally: timer.cancel()


def _hops(loc, end, socks):
    hops = 0
    while True:
        host, ip, target = check(loc)
        left = end - time.monotonic()
        if left <= 0: raise Blocked("too slow: more than %d seconds" % DEADLINE)
        try: status, hd, r = _get(ip, host, target, TIMEOUT if TIMEOUT < left else left, socks)
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            if time.monotonic() >= end: raise Blocked("too slow: more than %d seconds" % DEADLINE) from e
            raise Blocked("the fetch failed (%s)" % type(e).__name__) from e
        try: return _done(loc, status, hd, r, end)
        except _Redirect as x:
            hops += 1
            if hops > REDIRECTS: raise Blocked("more than %d redirects" % REDIRECTS) from x
            loc = urllib.parse.urljoin(loc, x.args[0])


class _Redirect(Exception):
    pass


def _body(r, end):
    """the body read in chunks, the deadline checked after each: at most MAX_BYTES + 1"""
    out = bytearray()
    while len(out) <= MAX_BYTES:
        if time.monotonic() >= end: raise Blocked("too slow: more than %d seconds" % DEADLINE)
        try: c = r.read1(CHUNK if CHUNK < MAX_BYTES + 1 - len(out) else MAX_BYTES + 1 - len(out))
        except (OSError, http.client.HTTPException) as e:
            if time.monotonic() >= end: raise Blocked("too slow: more than %d seconds" % DEADLINE) from e
            raise Blocked("the read failed (%s)" % type(e).__name__) from e
        if not c: break
        out += c
    if time.monotonic() >= end: raise Blocked("too slow: more than %d seconds" % DEADLINE)
    return bytes(out)


def _done(loc, status, hd, r, end):
    """one hop's answer: a redirect raised, else the checked body"""
    if status in (301, 302, 303, 307, 308) and hd.get("location"): raise _Redirect(hd["location"])
    if hd.get("content-length", "").isdigit() and int(hd["content-length"]) > MAX_BYTES: raise Blocked("larger than %d bytes" % MAX_BYTES)
    body = _body(r, end)
    if len(body) > MAX_BYTES: raise Blocked("larger than %d bytes" % MAX_BYTES)
    ct = (hd.get("content-type") or "").split(";")[0].strip().lower()
    cs = re.search(r"charset=([A-Za-z0-9_.:-]+)", hd.get("content-type") or "")
    return {"final": loc, "status": status, "content_type": ct, "charset": cs.group(1) if cs else None, "body": body}


def fold(k):
    """a meta or link key a step can copy: lower case, every other character _"""
    return re.sub(r"[^a-z0-9_]", "_", str(k).strip().lower())[:64] or "_"


class _Head(html.parser.HTMLParser):
    def __init__(s, base):
        super().__init__(convert_charrefs=True)
        s.base, s.title, s.meta, s.link, s.links, s.ld, s.anchors = base, None, {}, {}, [], [], []
        s._in_title = s._in_ld = False; s._buf = []; s._head_done = False; s._had = set()
    def _abs(s, h): return urllib.parse.urljoin(s.base, h.strip()) if isinstance(h, str) and h.strip() else None
    def _meta(s, a):
        k = a.get("name") or a.get("property") or a.get("itemprop")
        if k and "content" in a and fold(k) not in s.meta: s.meta[fold(k)] = a["content"].strip()[:2000]
    def _link(s, a):
        h = s._abs(a.get("href"))
        if h:
            one = {"rel": " ".join(a.get("rel", "").lower().split()), "href": h}
            for k in ("sizes", "type"):
                if a.get(k): one[k] = a[k].strip()[:80]
            s.links.append(one)
            for r in one["rel"].split(): s.link.setdefault(fold(r), h)
    def _anchor(s, a):
        h = s._abs(a.get("href"))
        if h and urllib.parse.urlsplit(h).scheme in ("http", "https") and h not in s._had and len(s.anchors) < ANCHORS:
            s._had.add(h); s.anchors.append(h)
    def handle_starttag(s, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "body": s._head_done = True
        if tag == "title" and s.title is None and not s._head_done: s._in_title, s._buf = True, []
        elif tag == "meta" and not s._head_done: s._meta(a)
        elif tag == "link" and not s._head_done: s._link(a)
        elif tag == "script" and a.get("type", "").strip().lower() == "application/ld+json": s._in_ld, s._buf = True, []
        elif tag == "a": s._anchor(a)
    def handle_endtag(s, tag):
        if tag == "title" and s._in_title: s._in_title = False; s.title = " ".join("".join(s._buf).split())[:500]
        elif tag == "script" and s._in_ld:
            s._in_ld = False
            try: s.ld.append(json.loads("".join(s._buf)))
            except ValueError: pass
        elif tag == "head": s._head_done = True
    def handle_data(s, d):
        if s._in_title or s._in_ld: s._buf.append(d)


def parse_html(text, base):
    """the <head> and the anchors of one HTML text, read as written"""
    p = _Head(base)
    try: p.feed(text); p.close()
    except Exception: pass                                   # a broken document answers what was read before the break
    head = {"meta": p.meta, "link": p.link, "links": p.links[:100], "ld_json": p.ld[:20]}
    if p.title is not None: head["title"] = p.title
    return head, p.anchors


def fetch_url(loc):
    """the step's answer"""
    g = get(loc)
    out = {"final": g["final"], "status": g["status"], "content_type": g["content_type"], "bytes": len(g["body"])}
    if g["content_type"] in ("text/html", "application/xhtml+xml"):
        try: text = g["body"].decode(g["charset"] or "utf-8", "replace")
        except LookupError: text = g["body"].decode("utf-8", "replace")
        out["head"], out["anchors"] = parse_html(text, g["final"])
    return out


SNIFF = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",), "image/gif": (b"GIF87a", b"GIF89a"),
         "image/x-icon": (b"\x00\x00\x01\x00",), "application/pdf": (b"%PDF-",)}


def sniffs(ct, b):
    """the first bytes agree with the content type (webp: RIFF....WEBP; text/plain: utf-8 text)"""
    if ct == "image/webp": return b[:4] == b"RIFF" and b[8:12] == b"WEBP"
    if ct == "text/plain":
        try: b.decode("utf-8"); return True
        except UnicodeDecodeError: return False
    return any(b.startswith(m) for m in SNIFF.get(ct, ()))


def shrunk(ct, b, max_px):
    """b, or b shrunk so that neither side passes max_px (aspect kept, the same format). Blocked when it must be shrunk and there is no
    image library. The same bytes give the same result for one version of the library."""
    if not max_px or not ct.startswith("image/") or ct == "image/x-icon": return b
    w, h = size_of(ct, b)
    if not w or not h: raise Blocked("the image's size cannot be read from its header, so it is not shrunk")
    if w <= max_px and h <= max_px: return b
    if w * h > MAX_PIXELS: raise Blocked("the image is %dx%d, more than %d pixels to decode" % (w, h, MAX_PIXELS))
    Image = _Image
    if Image is None:
        raise Blocked("the image is %dx%d, more than max_px %d, and this process has no image library to shrink it" % (w, h, max_px))
    try: return _shrink(Image, ct, b, max_px)
    except Image.DecompressionBombError as exc: raise Blocked("the image is more than %d pixels to decode" % MAX_PIXELS) from exc
    except (Image.UnidentifiedImageError, OSError, ValueError, SyntaxError, KeyError) as e: raise Blocked("the image cannot be read (%s)" % type(e).__name__) from e


def _shrink(Image, ct, b, max_px):
    im = Image.open(io.BytesIO(b))
    if im.width * im.height > MAX_PIXELS: raise Image.DecompressionBombError("over")
    if im.width <= max_px and im.height <= max_px: return b
    fmt = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP", "image/gif": "GIF"}[ct]
    if fmt == "JPEG": im.draft("RGB", (max_px, max_px))   # decoded smaller from the start, not at full size
    im = im.convert("RGBA" if fmt in ("PNG", "WEBP") else "RGB") if fmt != "GIF" else im
    im.thumbnail((max_px, max_px), Image.LANCZOS)
    out = io.BytesIO(); im.save(out, fmt, **({"quality": 85} if fmt in ("JPEG", "WEBP") else {}))
    return out.getvalue()


def size_of(ct, b):
    """(width, height) read from the header, or (None, None)"""
    try:
        if ct == "image/png" and len(b) >= 24: return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
        if ct == "image/gif" and len(b) >= 10: return int.from_bytes(b[6:8], "little"), int.from_bytes(b[8:10], "little")
        if ct == "image/webp" and len(b) >= 30 and b[:4] == b"RIFF" and b[8:12] == b"WEBP":
            k = b[12:16]
            if k == b"VP8X": return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
            if k == b"VP8 ": return int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF
            if k == b"VP8L" and b[20] == 0x2F:
                v = int.from_bytes(b[21:25], "little"); return 1 + (v & 0x3FFF), 1 + ((v >> 14) & 0x3FFF)
        if ct == "image/jpeg":
            i = 2
            while i + 9 < len(b):
                if b[i] != 0xFF: i += 1; continue
                m = b[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
                i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    except (IndexError, ValueError): pass
    return None, None


def keep(loc, types, max_px):
    """the fetched file, checked: -> {final, content_type, content (base64), bytes}"""
    g = get(loc)
    if g["status"] != 200: raise Blocked("the fetch answered %d" % g["status"])
    ct = g["content_type"]
    if ct not in types: raise Blocked("content type %s is not one the step keeps" % (ct or "none"))
    if not sniffs(ct, g["body"]): raise Blocked("the bytes are not %s" % ct)
    b = shrunk(ct, g["body"], max_px)
    return {"final": g["final"], "content_type": ct, "content": base64.b64encode(b).decode(), "bytes": len(b)}

"""Where a brain is, and that a credential goes to no other place."""
import urllib.parse


def origin_of(url, what="--brain"):
    """https://brain.example, or http on this machine only"""
    parts = urllib.parse.urlsplit(url.rstrip("/"))
    if parts.scheme not in ("https", "http") or not parts.netloc:
        raise SystemExit("%s is an origin such as https://brain.example" % what)
    if "@" in parts.netloc:
        raise SystemExit("%s: an address with no user or password in it" % what)
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("%s: https, or http on loopback" % what)
    return "%s://%s" % (parts.scheme, parts.netloc)


def same_origin(url, origin):
    """True when url has the scheme, host and port of origin (a default port written out or not)"""
    try:
        a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(origin)
        ports = {"https": 443, "http": 80}
        return (a.scheme, a.hostname, a.port or ports.get(a.scheme)) == (b.scheme, b.hostname, b.port or ports.get(b.scheme))
    except (ValueError, TypeError, AttributeError):
        return False


def posts_only_to(origin, url, what):
    """a credential goes only to the sign-in's own origin: else stop, naming both, before anything is sent"""
    if not isinstance(url, str) or not same_origin(url, origin):
        shown = url if isinstance(url, str) else repr(url)
        parts = urllib.parse.urlsplit(shown) if isinstance(url, str) else None
        there = "%s://%s" % (parts.scheme, parts.netloc) if parts and parts.scheme else shown
        raise SystemExit("the %s for the sign-in to %s is at another origin, %s: nothing was sent. Sign in again: "
                         "`python3 -m pkg signin --brain %s`" % (what, origin, there, origin))
    return url

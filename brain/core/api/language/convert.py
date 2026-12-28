"""The named conversions of a mapped value: links, whole numbers, times and lists."""

import datetime
import re

from core.api.language import forms

CONVERTERS = ("string", "int", "time", "bool", "url", "self_status", "link", "link_word", "int_list")
INT_LIST_MAX = 64  # int_list: a list of at most this many whole numbers, each as "int" reads it
LINK_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?){1,8}$")
LINK_PATH = re.compile(r"^/[A-Za-z0-9._~/-]{0,99}$")
LINK_SCAN = (64, 20000)   # link: at most this many texts under the path, each read up to this many characters
URL_IN_TEXT = re.compile(r"https://[A-Za-z0-9.-]{1,253}(?::[0-9]{1,5})?(?:/[^\s<>\"']{0,1000})?")


# epoch_ms: whole thousandths of a second since 1970 (a number or a digit string) as an RFC 3339 UTC time.
# link: {copy, as: "link", hosts: [1..8 names], path_prefix?}: the first https link, in order, in the texts under the path whose host is
# one of hosts or under one, and whose path starts with path_prefix (default "/") and goes on past it. Anything else is absent: no guess.
# at_host: {copy, as: "at_host"}: the text after a text's one @, lowercased, when it is a host name (LINK_HOST); anything else (no @, two,
# nothing before it, a space before it, not a text) is absent.
CONVERT = ("epoch_ms", "link", "at_host")


def at_host(x):
    """the host name after a text's one @, lowercased, or None: exactly one @, something with no space before it, a host name after it"""
    if not isinstance(x, str) or len(x) > 254 or x.count("@") != 1: return None
    before, host = x.strip().split("@")
    host = host.lower()
    return host if before and not any(c.isspace() for c in before) and LINK_HOST.match(host) else None


def texts(x, out=None, depth=0):
    """the strings under a value, in order (a string itself; a list's or an object's values, depth first), at most LINK_SCAN[0]"""
    out = [] if out is None else out
    if len(out) >= LINK_SCAN[0] or depth > 8: return out
    if isinstance(x, str): out.append(x[:LINK_SCAN[1]])
    elif isinstance(x, list):
        for y in x: texts(y, out, depth + 1)
    elif isinstance(x, dict):
        for y in x.values(): texts(y, out, depth + 1)
    return out


def https_links(t):
    """the https links in a text, in order, as they are (a closing stop or bracket left out)"""
    return (m.group(0).rstrip(".,;:)]") for m in URL_IN_TEXT.finditer(t))


def path_plain(path):
    """a link's path names no step up or aside: no "." or ".." segment, written out or as %2e, and no %2f or %5c that a far side
    would read as a separator. Only such a path is held to a prefix its author named"""
    low = path.split("?")[0].split("#")[0].lower()
    if "%2e" in low or "%2f" in low or "%5c" in low or "\\" in low: return False
    return not any(seg in (".", "..") for seg in low.split("/"))


def first_link(x, links):
    """(link, word) of the first https link in the texts under x that one of links names (texts in order, links in a text by place,
    the first entry that names it), or None"""
    for t in texts(x):
        for u in https_links(t):
            host, _, rest = u[8:].partition("/")
            host = host.split(":")[0].lower(); path = "/" + rest
            if not path_plain(path): continue
            for e in links or ():
                if (host == e["host"] or (e.get("sub") is True and host.endswith("." + e["host"]))) and path.startswith(e["path"]) and len(path) > len(e["path"]): return u, e["word"]
    return None


def convert(c, x, links=None):
    """(ok, value) by a converter of mapping.v1; ok False: present but does not convert. links: the mapping's own (link, link_word)"""
    if c is None: return (True, x) if isinstance(x, (str, int, float, bool)) and x is not None else (False, None)
    if c == "string": return conv_string(x)
    if c == "int": return conv_int(x)
    if c == "bool": return (True, x) if isinstance(x, bool) else (False, None)
    if c == "int_list": return conv_int_list(x)
    if c == "url": return conv_first_https(x)
    if c == "self_status": return conv_self_status(x)
    if c in ("link", "link_word"):  # the first link the mapping's links name, anywhere in the texts under the path; or its word
        r = first_link(x, links)
        return (True, r[0] if c == "link" else r[1]) if r else (False, None)
    if c == "time": return conv_time(x)
    return False, None


def conv_string(x): return (True, x if isinstance(x, str) else ("true" if x is True else "false" if x is False else str(x))) if isinstance(x, (str, int, float, bool)) else (False, None)


def conv_int_list(x):  # a list of at most INT_LIST_MAX whole numbers, each as "int" reads it; else absent
    if not isinstance(x, list) or len(x) > INT_LIST_MAX: return False, None
    got = [convert("int", y) for y in x]
    return (True, [v for _, v in got]) if all(ok for ok, _ in got) else (False, None)


def conv_first_https(x):  # the first https link in a text (e.g. a link inside a longer text), as it is
    u = next(https_links(x), None) if isinstance(x, str) else None
    return (True, u) if u else (False, None)


def conv_int(x):
    if forms.is_int(x): return True, x
    if isinstance(x, float) and x.is_integer(): return True, int(x)
    if isinstance(x, str) and re.fullmatch(r"-?[0-9]{1,18}", x): return True, int(x)
    return False, None


def conv_self_status(x):  # a list of attendees -> the responseStatus of the ONE entry with self true
    mine = [a for a in x if isinstance(a, dict) and a.get("self") is True] if isinstance(x, list) else []
    return (True, mine[0]["responseStatus"]) if len(mine) == 1 and mine[0].get("responseStatus") in forms.SELF_STATUS else (False, None)


def conv_time(x):
    if not isinstance(x, str) or not forms.TIME.match(x): return False, None
    try: t = datetime.datetime.fromisoformat(x.replace("Z", "+00:00"))
    except ValueError: return False, None
    return True, t.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")

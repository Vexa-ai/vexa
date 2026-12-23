"""Free text as it may be shown: credentials in it are masked, the rest stays as it is.

Masked: the user part of any ``scheme://user:password@host``, the secret parameters of a meeting link
(``meeting_url_redaction``), also percent-encoded inside another link, the value of a credential-named
``name=value``, ``"name": "value"`` or ``("name", "value")``, the value of a pair whose name is a credential's
(``"name": "ADMIN_TOKEN", "value": "x"``), a ``Cookie`` line, what follows ``Authorization:``, ``Bearer`` or
``Basic``, token shapes (a JWT, an API key with a known prefix), and the address or header value that a request's
error quotes.

A run longer than ``_PEEK`` counts as a credential and is masked to its end; a shorter one after ``name:``
in prose is masked when it looks generated. Every step reads a character a bounded number of times, so twice
the text is twice the work. Callers bound the length too (``runtime_fault``).

Left as they are on purpose: a plain word or a short number after an unquoted ``name:`` ("token: expired",
"passcode: 123456"), a count under a plural name ("max_tokens=5"), a word after a name with no sign
("the token abc"), ``pass=``, ``key=`` and names in other languages outside a link, a random string with
nothing that names it, and a link's password that begins like a port (digits) and holds a "/".
"""
from __future__ import annotations

import re

from vexa_meeting_api.doors.outbound.meeting_url import _is_secret_name, redact_urls_in

MASK = "***"
#: How a credential's name ends, lower-cased and without ``-`` and ``_``.
NAMES = ("token", "secret", "password", "passwd", "pwd", "passcode", "passphrase", "apikey", "accesskey",
         "secretkey", "privatekey", "signingkey", "credential", "jwt", "zak", "authorization", "signature",
         "cookie", "tokens", "secrets", "passwords", "credentials", "cookies")
_PLURAL = ("tokens", "secrets", "passwords", "credentials", "cookies")
#: The same, but only as the whole name or after a "_": ordinary words end in it.
WORDS = ("sig",)
#: A name/value pair, as an environment variable or a header is listed.
PAIR_NAMES = ("name", "key", "header", "field", "variable", "param", "parameter")
PAIR_VALUE = "value"
_PEEK = 256
#: What a token starts with -> how many more characters make it one. A JWT's header alone is longer, and
#: the letters also occur in words and names.
PREFIXES = {"eyJ": 13, "vxa_": 8, "sk-": 12, "sk_live_": 8, "sk_test_": 8, "whsec_": 8, "ghp_": 12,
             "github_pat_": 12, "glpat-": 12, "xoxb-": 12, "xoxp-": 12, "AKIA": 16, "AIza": 20, "ya29.": 12}
_INSIDE_A_WORD = ("eyJ", "vxa_")                          # unmistakable wherever they stand

# One character set each: a match is a single pass.
_TOKEN = re.compile(r"[A-Za-z0-9_-]*")
_TOKEN_DOTS = re.compile(r"[A-Za-z0-9_.-]*")
_URL = re.compile(r"[^\s<>\"'`]*")
_HOST = re.compile(r"[^\s<>\"'`/?#]*")
_VALUE = re.compile(r"[^\s&;,<>\"'`)}\]|\\]*")
_OPERATOR = re.compile(r"[=:>]*")
_SPACES = re.compile(r"[ \t]*")
#: A request's error that quotes what it was given, as JavaScript's ``fetch`` words it: an address, up to the end of the
#: text, and a header's value, up to the words after it.
_QUOTED_ADDRESS = re.compile(r"(Failed to parse URL from |URL that includes credentials: |Invalid URL: ).+", re.DOTALL)
_QUOTED_HEADER = re.compile(r"(Headers\.[a-z]{1,16}: [\\\"']{1,8}).*?(?=[\\\"']{1,8} is an invalid header|\Z)", re.DOTALL)
_GAP = re.compile(r"(?:\s|\\[nrt]){0,64}")                  # between a quoted name, its sign and a quoted value
_LINE = re.compile(r"(?:[^\n\r\\]|\\(?![nr]))*")
_NO_VALUE = frozenset(("null", "none", "nil", "true", "false", "undefined"))
_COUNT = re.compile(r"\d{1,9}")
_OPEN = {"{": "}", "[": "]"}
_BRACKETS = re.compile(r"[\[\]{}]")
_SCHEMES = re.compile(r"bearer|basic", re.IGNORECASE | re.ASCII)
#: ``Authorization: <scheme> <value>``; the last two are followed by a list.
_AUTH_SCHEME = re.compile(r"(?:bearer|basic|token|apikey|api-key|negotiate|ntlm|(digest|aws4-hmac-sha256))[ \t]+", re.IGNORECASE)
_ASSIGN = re.compile(r"[=:,]")
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
#: After the sign of a pair's name: the name it gives, in quotes or not.
_NAMED = re.compile(r">?[\\\"'\s]{0,16}([A-Za-z0-9_-]{1,64})(?![\w-])")
_KEY = {k: re.compile(r"\b(?:" + "|".join(names) + r")[\\\"']{0,8}[ \t]{0,8}[=:]", re.IGNORECASE)
        for k, names in ((PAIR_NAMES, PAIR_NAMES), (PAIR_VALUE, (PAIR_VALUE,)))}
_APART = re.compile(r"[{}]|\n[ \t]{0,32}-")                # another object, or another item of a YAML list
_NEAR = 200
_QUOTES = ("\"", "'")
_ESCAPED = ("\\n", "\\r", "\\t")
_DIGIT = re.compile(r"\d")
_THEN_COLON = re.compile(r"[\\\"']{0,8}[ \t]{0,8}:")
_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


def is_credential_name(name: object) -> bool:
    if not isinstance(name, str):
        return False
    n = name[-64:].lower().replace("-", "_")
    return n.replace("_", "").endswith(NAMES) or any(n == w or n.endswith("_" + w) for w in WORDS)


def is_count(name: object, value: object) -> bool:
    """``max_tokens`` = 5: how many, not which."""
    return (isinstance(name, str) and name[-64:].lower().endswith(_PLURAL)
            and bool(_COUNT.fullmatch(str(value) if type(value) is int else value if isinstance(value, str) else "")))


def names_a_credential(value: object) -> bool:
    """``value`` is itself a credential's name and nothing more: ``ADMIN_TOKEN``, ``x-api-key``."""
    return isinstance(value, str) and bool(_NAME.fullmatch(value)) and is_credential_name(value)


def _opaque(value: str) -> bool:
    """Looks generated, not written: a word after ``token:`` is prose. Longer than ``_PEEK``, it is no word."""
    if len(value) > _PEEK:
        return True
    rest = value[1:]
    return len(value) >= 8 and (_DIGIT.search(value) is not None or (rest != rest.lower() and value != value.upper()))


def _authorities(text: str) -> str:
    out, pos, last = [], 0, text.rfind("@")
    run = ahead = -1                                       # where this run of link characters ends; the next "@"
    while (i := text.find("://", pos, last + 1)) >= 0:
        start = i + 3
        host = _HOST.match(text, start).end()
        at = text.rfind("@", start, host)
        if at < 0:
            # a password may hold "/", "?", "#", a space or a quote; a port is digits
            name, colon, port = text[start:min(host, start + _PEEK)].partition(":")
            if colon and not port.isdigit() and not name.startswith("["):
                run = run if run >= host else _URL.match(text, host).end()
                ahead = ahead if ahead >= host else text.find("@", host)
                if 0 <= ahead < run:
                    at = text.rfind("@", ahead, run)
                elif port and 0 <= ahead <= host + _PEEK and _HOST_CHAR.match(text, ahead + 1) \
                        and not _ELSEWHERE.search(text, host, ahead):
                    at = ahead
        out.append(text[pos:start])
        pos = start
        if at >= 0:
            out.append(MASK)
            pos = at
    out.append(text[pos:])
    return "".join(out)


_HOST_CHAR = re.compile(r"[A-Za-z0-9\[]")
_ELSEWHERE = re.compile(r"://|\n")                         # the "@" belongs to something else

# ── percent-encoded, once or more: ``?url=%2Fl%2F..%3Fp%3Dx%26..`` ──
_ENC_SIGN = re.compile(r"%(?:25)*3([DdAa])")
_ENC_END = re.compile(r"[&\s<>\"'`]|%(?:25)*(?:26|2[23]|27|3[Bb]|5[Cc]|7[Dd]|0[AaDd])")
_ENC_QUOTE = re.compile(r"%(?:25)*2[27]")
_ENC_OPENS = re.compile(r"(?:%(?:25)*20|\+){0,8}%(?:25)*2[27]")
_ENC_CODE = re.compile(r"(?:25)*[0-9A-Fa-f]{2}")          # what is left of "%3F" in front of a name
_ENC_AUTHORITY = re.compile(r"%(?:25)*3[Aa](?:/|%(?:25)*2[Ff]){2}")
_ENC_HOST_END = re.compile(r"[&\s<>\"'`/]|%(?:25)*(?:2[Ff]|3[Ff]|2[236]|27)")
_ENC_AT = re.compile(r"%(?:25)*40|@")


def _name_before(text: str, pos: int, end: int) -> str:
    """The name that ends at ``end``, without the code of the sign before it."""
    begin = end
    while begin > pos and end - begin < 64 and text[begin - 1] in _NAME_CHARS:
        begin -= 1
    code = _ENC_CODE.match(text, begin, end) if text[begin - 1:begin] == "%" else None
    return text[code.end() if code else begin:end]


def _encoded(text: str) -> str:
    out, pos = [], 0
    for m in _ENC_SIGN.finditer(text):
        if m.start() < pos:
            continue
        link = _ENC_AUTHORITY.match(text, m.start())
        if link:
            end = _ENC_HOST_END.search(text, link.end())
            ats = list(_ENC_AT.finditer(text, link.end(), end.start() if end else len(text)))
            if ats:
                out += [text[pos:link.end()], MASK]
                pos = ats[-1].start()
            continue
        at, back = m.end(), m.start()
        percent = text.rfind("%", max(pos, back - 24), back)
        quoted = percent >= 0 and _ENC_QUOTE.fullmatch(text, percent, back) is not None
        name = _name_before(text, pos, percent if quoted else back)
        if m[1] in "Aa":
            opened = _ENC_OPENS.match(text, at)
            if not (quoted and opened and is_credential_name(name)):
                continue
            at = opened.end()
            end = _ENC_QUOTE.search(text, at)
        elif _is_secret_name(name) or is_credential_name(name):
            end = _ENC_END.search(text, at)
        else:
            continue
        stop = end.start() if end else len(text)
        if stop > at:
            out += [text[pos:at], MASK]
            pos = stop
    out.append(text[pos:])
    return "".join(out)


def _closing(text: str, at: int, quote: str, escapes: int) -> int:
    """Where the quoted value that begins at ``at`` ends. Its quote was opened after ``escapes`` backslashes;
    one with more of them (an odd number, when there were none) is part of the value."""
    stop = text.find(quote, at)
    while stop >= 0:
        back = stop
        while back > at and text[back - 1] == "\\":
            back -= 1
        run = stop - back
        if run <= escapes or (escapes == 0 and run % 2 == 0):
            return stop
        stop = text.find(quote, stop + 1)
    return len(text)


def _partner(text: str, at: int, key: object) -> int:
    """Where the sign of the pair's other half ends, when that begins within ``_NEAR`` of ``at``; else -1."""
    other = _KEY[key].search(text, at, at + _NEAR)
    return -1 if other is None or _APART.search(text, at, other.start()) else other.end()


def _bracketed(text: str, at: int) -> int:
    """Where the list or object that opens at ``at`` ends; the text's end when it never closes."""
    depth = 0
    for m in _BRACKETS.finditer(text, at):
        depth += 1 if m[0] in _OPEN else -1
        if depth == 0:
            return m.end()
    return len(text)


class _Values:
    """Reads the value that begins at a position. An unquoted run is read once, however many names lead into it."""

    def __init__(self, text: str) -> None:
        self.text, self._from, self._to = text, 0, -1

    def read(self, at: int) -> "tuple[int, int, bool]":
        """Where it begins, where it ends, and whether it is in quotes."""
        text = self.text
        if text[at:at + 1] in ("b", "u") and text[at + 1:at + 2] in _QUOTES:
            at += 1                                        # Python's b'...'
        first = at
        while text[at:at + 1] == "\\":
            at += 1
        if text[at:at + 1] in _QUOTES:
            return at + 1, _closing(text, at + 1, text[at], at - first), True
        if not self._from <= at <= self._to:
            self._from, self._to = at, _VALUE.match(text, at).end()
        return at, self._to, False


_OPENS = re.compile(r"[bu]?\\*[\"']|[\[{]")


def _cookie(name: str) -> bool:
    return name.lower().endswith("cookie")


def _authorization(name: str) -> bool:
    return name.lower().endswith("authorization")


def _assigned(text: str) -> str:
    out, pos, values = [], 0, _Values(text)
    for m in _ASSIGN.finditer(text):
        i = m.start()
        if i < pos:
            continue                                       # inside a value that is masked already
        sign, end = text[i], i
        while end > pos and text[end - 1] in " \t":
            end -= 1
        back = end
        while back > max(pos, i - 64) and (text[back - 1].isspace() or text[back - 2:back] in _ESCAPED):
            back -= 1 if text[back - 1].isspace() else 2
        if back < end and text[back - 1:back] in _QUOTES:
            end = back                                     # "token"\n: "x"
        spaced, quotes = end < i, end
        while end > pos and text[end - 1] in "\"'\\":
            end -= 1
        begin = end
        while begin > pos and end - begin < 64 and text[begin - 1] in _NAME_CHARS:
            begin -= 1
        name = text[begin:end]
        if sign == "," and (end == quotes or text[begin - 1:begin] not in _QUOTES):
            continue                                       # only a name in quotes has its value after a comma
        if is_credential_name(name):
            after = i + 1 if sign == "," else _OPERATOR.match(text, i + 1).end()
            given = "=" in text[i:after]
            field = end < quotes                           # "token": a name in quotes is a field, not prose
            at = after if given and not spaced and text[after - 1] != ":" else _SPACES.match(text, after).end()
            if field:
                gap = _GAP.match(text, at).end()
                at = gap if _OPENS.match(text, gap) else at
            opened = at
            if field and sign != "," and text[at:at + 1] in _OPEN:
                stop = at + 2 if text[at + 1:at + 2] == _OPEN[text[at]] else _bracketed(text, at)
                if stop == at + 2:
                    continue                               # nothing in it
                out += [text[pos:at], MASK]
                pos = stop
                continue
            at, stop, quoted = values.read(at)
            value = text[at:min(stop, at + _PEEK + 1)]
            if sign == ",":
                if not quoted or _THEN_COLON.match(text, stop):
                    continue                               # the next one is a key: {"type": "token", "id": 1}
            elif is_count(name, value):
                continue
            elif not quoted and not given and _cookie(name) and "=" in text[opened:opened + _PEEK]:
                stop = _LINE.match(text, at).end()
            elif not quoted and not given and _authorization(name) and (scheme := _AUTH_SCHEME.match(text, at)):
                at = scheme.end()
                stop = _LINE.match(text, at).end() if scheme[1] else values.read(at)[1]
            elif not (quoted or given or _opaque(value) or (field and value.lower() not in _NO_VALUE)):
                continue
            elif given and not quoted and _SCHEMES.fullmatch(text, at, stop):
                at, stop, _ = values.read(_SPACES.match(text, stop).end())      # Authorization=Bearer x
        elif sign != "," and name.lower() in PAIR_NAMES:
            named = _NAMED.match(text, i + 1)
            after = _partner(text, named.end(), PAIR_VALUE) if named and is_credential_name(named[1]) else -1
            if after < 0:
                continue
            at, stop, _ = values.read(_SPACES.match(text, after).end())
        elif sign != "," and name.lower() == PAIR_VALUE:
            at, stop, _ = values.read(_SPACES.match(text, i + 1).end())
            after = _partner(text, stop, PAIR_NAMES)
            named = _NAMED.match(text, after) if after >= 0 else None
            if not (named and is_credential_name(named[1])):
                continue
        else:
            continue
        if stop > at:
            out += [text[pos:at], MASK]
            pos = stop
    out.append(text[pos:])
    return "".join(out)


def _schemes(text: str) -> str:
    out, pos = [], 0
    for m in _SCHEMES.finditer(text):
        at = _SPACES.match(text, m.end()).end()
        if at == m.end() or m.start() < pos:
            continue
        if _opaque(text[at:_VALUE.match(text, at, at + _PEEK + 1).end()]):
            out += [text[pos:at], MASK]
            pos = _VALUE.match(text, at).end()
    out.append(text[pos:])
    return "".join(out)


def _tokens(text: str) -> str:
    for prefix, more in PREFIXES.items():
        if prefix not in text:
            continue
        out, pos = [], 0
        while (i := text.find(prefix, pos)) >= 0:
            body = i + len(prefix)
            alone = i == 0 or not text[i - 1].isalnum() or prefix in _INSIDE_A_WORD
            if alone and _TOKEN.match(text, body, body + more).end() == body + more:
                end = _TOKEN_DOTS.match(text, body).end()
                while text[end - 1] == ".":                # the sentence's own full stop
                    end -= 1
                out += [text[pos:i], MASK]
            else:
                end = body
                out.append(text[pos:end])
            pos = end
        out.append(text[pos:])
        text = "".join(out)
    return text


def mask(text: str) -> str:
    """``text`` with its credentials masked; the same text when it has none."""
    text = _QUOTED_HEADER.sub(rf"\1{MASK}", _QUOTED_ADDRESS.sub(rf"\1{MASK}", text))
    if "://" in text:
        text = redact_urls_in(_authorities(text))
    if "%" in text:
        text = _encoded(text)
    return _tokens(_assigned(_schemes(text)))         # a name's value may end in the scheme's word

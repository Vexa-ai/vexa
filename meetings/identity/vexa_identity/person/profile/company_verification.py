"""Proving a company domain: by a DNS TXT record, or by the person's own verified address on it.

A verification has an end. It stands only for the company text it was made with, only while the address that
proved it is still the account's, and a TXT proof lapses unless it is checked again. An address at a consumer
mail provider proves nothing about a company.
"""
from __future__ import annotations

import os
import re
import secrets
import socket
import struct
import time
from typing import Any, Iterable, Mapping, Optional

#: Where the profile, the verification and the proof of the address stand in the person's own row.
PROFILE_KEY = "public_profile"
VERIFY_KEY = "company_verification"
EMAIL_VERIFIED_KEY = "email_verified"
#: The value the person adds as a TXT record is this prefix and a random token.
TXT_PREFIX = "vexa-verify="
#: The resolver asked for TXT records; unset, the first nameserver of /etc/resolv.conf.
RESOLVER_ENV = "VEXA_DNS_RESOLVER"
#: How long a DNS TXT verification stands before it must be checked again (a removed record lapses).
VERIFY_TTL_S = 30 * 86400
#: Consumer mail providers: an address on one proves nothing about a company, and nobody verifies them.
FREE_MAIL = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
    "ymail.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me",
    "gmx.de", "gmx.net", "gmx.com", "web.de", "mail.com", "yandex.ru", "yandex.com", "mail.ru",
    "zoho.com", "fastmail.com", "tutanota.com", "tuta.io", "qq.com", "163.com", "126.com",
    "hey.com", "duck.com", "outlook.de", "hotmail.de", "hotmail.co.uk", "yahoo.co.uk", "yahoo.de",
    "t-online.de", "orange.fr", "free.fr", "laposte.net", "libero.it", "seznam.cz", "wp.pl"})
_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
#: How an inbox was proven at sign-in: an emailed link the person opened, or an identity provider
#: that vouches for the address (Google's `email_verified`, a configured Microsoft tenant).
_VIA = re.compile(r"^(magic_link|oidc:[a-z0-9_.-]{1,40})$")


class Refused(ValueError):
    def __init__(self, detail: dict):
        super().__init__(str(detail))
        self.detail = detail


def start_verification(data: Mapping[str, Any], domain: str) -> dict:
    """Begin verifying a domain: a new token is kept with it and any earlier proof is dropped."""
    d = str(domain or "").strip().lower().rstrip(".")
    if not _DOMAIN.match(d):
        raise Refused({"refused": "a company domain like example.org"})
    if d in FREE_MAIL:
        raise Refused({"refused": f"{d} is a consumer mail provider, not a company domain"})
    out = dict(data or {})
    out[VERIFY_KEY] = {"domain": d, "txt": TXT_PREFIX + secrets.token_urlsafe(18)}
    return out


def check_verification(data: Mapping[str, Any], *, txt_records: Iterable[str], email: str = "",
                       email_verified: bool = False, now: Optional[float] = None) -> dict:
    """Verified when the domain's TXT records carry the token, or the person's own VERIFIED email is
    on the domain (an admin email on it)."""
    out = dict(data or {})
    v = dict(out.get(VERIFY_KEY) or {})
    if not v.get("domain"):
        return out
    now = time.time() if now is None else now
    addr = str(email or "").strip().lower()
    method = None
    if v.get("txt") and any(str(t).strip().strip('"') == v["txt"] for t in txt_records or []):
        method = "dns_txt"
    elif (email_verified and v["domain"] not in FREE_MAIL and addr.rsplit("@", 1)[-1] == v["domain"]):
        method = "admin_email"
    if method:
        # bound to what it proves: the company text now, and (by email) the address that proved it
        v.update(verified_at=now, checked_at=now, method=method, company=company_text(out),
                 email=addr if method == "admin_email" else None)
    else:
        # a check that no longer proves it (the record removed, the address gone) lapses it at once
        for k in ("verified_at", "checked_at", "method", "company", "email"):
            v.pop(k, None)
    out[VERIFY_KEY] = v
    return out


def verified_domain(data: Mapping[str, Any], *, email: Optional[str] = None,
                    now: Optional[float] = None) -> Optional[str]:
    """The verified company domain while the verification still stands, else None. It stands only:
      - for the company text it was verified with (a renamed company loses the badge);
      - by email: while the account's address is still that address, on that domain, verified;
      - by DNS TXT: for VERIFY_TTL_S after the last successful check (a removed record lapses)."""
    v = (data or {}).get(VERIFY_KEY)
    if not isinstance(v, dict) or not v.get("verified_at") or v.get("domain") in FREE_MAIL:
        return None
    if v.get("company") is not None and v.get("company") != company_text(data):
        return None
    now = time.time() if now is None else now
    if v.get("method") == "admin_email":
        addr = str(email or "").strip().lower()
        if not addr or addr != v.get("email") or not email_is_verified(data, addr):
            return None
    elif v.get("method") == "dns_txt":
        if now - float(v.get("checked_at") or v.get("verified_at") or 0) > VERIFY_TTL_S:
            return None
    else:
        return None
    return v.get("domain")


def company_text(data: Mapping[str, Any]) -> str:
    """The company the person declares now, as a proof is compared with it."""
    profile = (data or {}).get(PROFILE_KEY)
    fields = (profile.get("fields") if isinstance(profile, dict) else None) or {}
    f = fields.get("company") or {}
    return str(f.get("value") or "").strip().casefold() if isinstance(f, dict) else ""


def record_email_verified(data: Mapping[str, Any], email: str, *, via: str, now: Optional[float] = None) -> dict:
    """Record that the account's address was proven at sign-in. Kept with the address it proves, so
    a later change of address lapses it."""
    if not _VIA.match(str(via or "")):
        raise Refused({"refused": "an email is verified by a sign-in link or an identity provider only"})
    out = dict(data or {})
    out[EMAIL_VERIFIED_KEY] = {"email": str(email or "").strip().lower(), "via": via,
                               "at": time.time() if now is None else now}
    return out


def email_is_verified(data: Mapping[str, Any], email: str) -> bool:
    rec = (data or {}).get(EMAIL_VERIFIED_KEY)
    return isinstance(rec, dict) and bool(email) and rec.get("email") == str(email).strip().lower()


def txt_records(domain: str, timeout: float = 3.0) -> list:
    """The domain's TXT strings, from the system resolver over UDP (stdlib; no extra dependency)."""
    server = os.environ.get(RESOLVER_ENV, "")
    if not server:
        try:
            for line in open("/etc/resolv.conf", encoding="utf-8"):
                if line.startswith("nameserver"):
                    server = line.split()[1]
                    break
        except OSError:
            return []
    if not server:
        return []
    qid = secrets.randbelow(0x10000)
    qname = b"".join(bytes([len(p)]) + p.encode("idna") for p in domain.split(".")) + b"\0"
    packet = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + qname + struct.pack(">HH", 16, 1)
    try:
        with socket.socket(socket.AF_INET6 if ":" in server else socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(packet, (server, 53))
            resp = s.recv(4096)
    except OSError:
        return []
    return parse_txt(resp, qid, domain)


def parse_txt(resp: bytes, qid: int, domain: str) -> list:
    """The TXT strings of one DNS answer — only a complete, successful answer to exactly this
    question with this id; anything else (another id, an error code, truncated, malformed) is []."""
    try:
        if len(resp) < 12:
            return []
        rid, flags, qd, an = struct.unpack(">HHHH", resp[:8])
        if rid != qid or not flags & 0x8000 or flags & 0x0200 or flags & 0x000F or qd != 1:
            return []
        i = 12

        def name_at(i: int) -> "tuple[str, int]":
            labels = []
            while True:
                n = resp[i]
                if n == 0:
                    return ".".join(labels), i + 1
                if n & 0xC0 == 0xC0:
                    return ".".join(labels), i + 2
                labels.append(resp[i + 1:i + 1 + n].decode("ascii", "strict").lower())
                i += n + 1
        qname, i = name_at(i)
        qtype, _qclass = struct.unpack(">HH", resp[i:i + 4])
        i += 4
        if qname != domain.lower().rstrip(".") or qtype != 16:
            return []
        out = []
        for _ in range(an):
            _n, i = name_at(i)
            rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", resp[i:i + 10])
            i += 10
            if i + rdlen > len(resp):
                return []
            if rtype == 16:
                j, parts = i, []
                while j < i + rdlen:
                    n = resp[j]
                    parts.append(resp[j + 1:j + 1 + n].decode("utf-8", "replace"))
                    j += n + 1
                out.append("".join(parts))
            i += rdlen
        return out
    except (IndexError, struct.error, UnicodeDecodeError):
        return []

"""Make a ticket and read one: `st1.<claims>.<Ed25519 signature>` (subject-ticket.v1).

A service that emits a person's fact signs who it is about, which calls it opens and until when. The
gateway's service door holds only the public keys and lets a call through when a ticket covers it, so a
caller that merely names a person opens nothing.
"""
from __future__ import annotations

import base64
import json
import re
import secrets
import time
from typing import Any, Callable, Iterable, Mapping, Optional

from vexa_auth.subject_ticket.classes import EVENT, ISSUER_CLASSES, KINDS, MAX_LIFETIME

VERSION = "st1"
TYPE = "subject-ticket.v1"
#: The header a ticket travels in, flows → door and caller → flows-api. Several tickets are joined
#: with "," (a token never contains one).
HEADER = "X-Vexa-Subject-Ticket"
#: The reaction refs key that carries a fact's tickets through flows (admission keeps it, a child
#: fact inherits it, a merge unions it).
REFS_KEY = "_tickets"
SIGNATURE_BYTES = 64
MAX_SKEW_SEC = 60
MAX_TOKEN_BYTES = 4096
MAX_TICKETS_PER_CALL = 16
_B64U = re.compile(r"[A-Za-z0-9_-]*")
_ISSUER = re.compile(r"[a-z][a-z0-9_-]{0,31}")


class TicketError(Exception):
    """A ticket that does not hold. `reason` is one stable word: malformed, unknown_issuer,
    bad_signature, lifetime_too_long, not_yet_valid, expired, issuer_not_allowed."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def mint(sign: Callable[[bytes], bytes], *, iss: str, sub: Any = "", cls: Iterable[str],
         evt: str, ttl: int, kind: str = EVENT, now: Optional[int] = None, mid: Any = None,
         native: str = "", addr: str = "", peers: Optional[Iterable[str]] = None,
         once: Optional[Iterable[str]] = None) -> str:
    """A ticket signed by `sign` (the producer's injected Ed25519 signer). Refuses (ValueError) a
    ticket its issuer could not have issued: an unknown issuer or kind, a class the issuer may not
    grant, a lifetime past the cap, no subject and no address."""
    if iss not in ISSUER_CLASSES:
        raise ValueError(f"unknown issuer {iss!r}")
    if kind not in KINDS or (iss, kind) not in MAX_LIFETIME:
        raise ValueError(f"{iss} does not issue {kind!r} tickets")
    classes = _str_list(cls)
    if not classes or any(c not in ISSUER_CLASSES[iss] for c in classes):
        raise ValueError(f"{iss} may grant only {sorted(ISSUER_CLASSES[iss])}, not {classes}")
    ttl = int(ttl)
    if ttl <= 0 or ttl > MAX_LIFETIME[(iss, kind)]:
        raise ValueError(f"a {iss} {kind} ticket lives at most {MAX_LIFETIME[(iss, kind)]}s")
    sub_s, addr_s = str(sub or "").strip(), str(addr or "").strip().lower()
    if not sub_s and not addr_s:
        raise ValueError("a ticket names a subject or an authenticated address")
    iat = int(now if now is not None else time.time())
    claims: dict = {"v": TYPE, "iss": iss, "kind": kind, "sub": sub_s, "cls": classes,
                    "evt": str(evt or "").strip(), "iat": iat, "exp": iat + ttl,
                    "jti": secrets.token_hex(12)}
    if mid not in (None, ""):
        claims["mid"] = str(mid).strip()
    if native:
        claims["native"] = str(native).strip()
    if addr_s:
        claims["addr"] = addr_s
    p = _str_list(peers, lower=True)
    if p:
        claims["peers"] = p
    o = _str_list(once)
    if o:
        claims["once"] = o
    body = VERSION + "." + _b64u(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode())
    sig = sign(body.encode("ascii"))
    if not isinstance(sig, (bytes, bytearray)) or len(sig) != SIGNATURE_BYTES:
        raise ValueError("the signer did not produce an Ed25519 signature")
    return body + "." + _b64u(bytes(sig))


def read(token: str, checks: Mapping[str, Callable[[bytes, bytes], bool]], *,
         now: Optional[int] = None, max_skew_sec: int = MAX_SKEW_SEC) -> dict:
    """The claims of a ticket one of `checks` verifies, or TicketError. The issuer named in the
    token picks the check; the signature is verified before any other claim is believed."""
    token = (token or "").strip()
    if not token or len(token) > MAX_TOKEN_BYTES:
        raise TicketError("malformed")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != VERSION:
        raise TicketError("malformed")
    try:
        payload, sig = _unb64u(parts[1]), _unb64u(parts[2])
        claims = json.loads(payload)
    except (ValueError, TypeError):
        raise TicketError("malformed") from None
    if not isinstance(claims, dict) or claims.get("v") != TYPE:
        raise TicketError("malformed")
    iss = claims.get("iss")
    if not isinstance(iss, str) or not _ISSUER.fullmatch(iss) or iss not in checks:
        raise TicketError("unknown_issuer")
    if len(sig) != SIGNATURE_BYTES or not checks[iss]((parts[0] + "." + parts[1]).encode("ascii"),
                                                      sig):
        raise TicketError("bad_signature")
    # signed by `iss` from here on; now hold it to what `iss` may issue
    kind, iat, exp = claims.get("kind"), claims.get("iat"), claims.get("exp")
    if (not isinstance(iat, int) or not isinstance(exp, int) or isinstance(iat, bool)
            or isinstance(exp, bool) or exp <= iat):
        raise TicketError("malformed")
    cap = MAX_LIFETIME.get((iss, kind))
    if cap is None:
        raise TicketError("issuer_not_allowed")
    if exp - iat > cap:
        raise TicketError("lifetime_too_long")
    cls = claims.get("cls")
    if (not isinstance(cls, list) or not cls
            or any(not isinstance(c, str) or c not in ISSUER_CLASSES.get(iss, ()) for c in cls)):
        raise TicketError("issuer_not_allowed")
    if not isinstance(claims.get("sub"), str) or not isinstance(claims.get("jti"), str):
        raise TicketError("malformed")
    if not claims["sub"].strip() and not str(claims.get("addr") or "").strip():
        raise TicketError("malformed")
    t = int(now if now is not None else time.time())
    if iat > t + max_skew_sec:
        raise TicketError("not_yet_valid")
    if t >= exp:
        raise TicketError("expired")
    return claims


def native_of(platform: Any, native_meeting_id: Any) -> str:
    """The `native` claim for a meeting: `"<platform>/<native_meeting_id>"`, or "" if either is
    missing."""
    p, n = str(platform or "").strip(), str(native_meeting_id or "").strip()
    return f"{p}/{n}" if p and n else ""


def split(header_value: Optional[str]) -> list:
    """The tickets in one header value (comma-joined), at most `MAX_TICKETS_PER_CALL`."""
    out = [t.strip() for t in str(header_value or "").split(",") if t.strip()]
    return out[:MAX_TICKETS_PER_CALL]


def join(tickets: Iterable[Any]) -> str:
    """One header value for `tickets` (duplicates and blanks dropped, order kept)."""
    seen, out = set(), []
    for t in tickets or ():
        s = str(t or "").strip()
        if s and s not in seen and "," not in s:
            seen.add(s)
            out.append(s)
    return ",".join(out[:MAX_TICKETS_PER_CALL])


def tickets_of(refs: Optional[Mapping[str, Any]]) -> list:
    """The tickets a reaction's refs carry (`REFS_KEY`), as a clean list."""
    raw = (refs or {}).get(REFS_KEY) if isinstance(refs, Mapping) else None
    if isinstance(raw, str):
        raw = [raw]
    return [str(t).strip() for t in (raw or []) if isinstance(t, str) and t.strip()]


def merged(*lists: Iterable[Any]) -> list:
    """Several ticket lists as one (union, first-seen order) — a fact delivered twice keeps the
    tickets of both deliveries."""
    seen, out = set(), []
    for lst in lists:
        for t in lst or ():
            s = str(t or "").strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def _str_list(values: Optional[Iterable[Any]], *, lower: bool = False) -> list:
    out = []
    for v in values or ():
        s = str(v or "").strip()
        if s:
            out.append(s.lower() if lower else s)
    return sorted(set(out))


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64u(text: str) -> bytes:
    if not _B64U.fullmatch(text or ""):
        raise ValueError("not base64url")
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _b64u(raw) != text:
        raise ValueError("not canonical base64url")
    return raw

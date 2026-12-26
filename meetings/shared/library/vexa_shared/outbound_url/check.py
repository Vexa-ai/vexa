"""May this service fetch a URL a person gave it. The answer is the URL together with the addresses it was
checked at, so nothing resolves the name again unchecked."""
from __future__ import annotations

from typing import List, Optional
from urllib.parse import urlsplit

from vexa_shared.outbound_url.addresses import (Resolver, is_blocked_hostname, is_blocked_ip,
                                                 literal_address, resolve_host)
from vexa_shared.outbound_url.allowance import OperatorAllowance


class SSRFError(ValueError):
    """A URL this module refuses. The message is safe to show the person who supplied it."""


class HostUnresolvedError(SSRFError):
    """The host has no address right now. Nothing is known against the URL, so a later try may pass."""


class PinnedURL:
    """A checked URL and the address(es) it was checked at.

    Deliberately NOT a ``str``: handing a re-resolvable hostname to a transport is the gap the pin
    closes, so the guard returns this handle and it is not ``==`` to the URL text.

    * ``.url`` — the URL text the transport dials (Host header and TLS SNI are the original host);
    * ``.host`` / ``.port`` / ``.scheme`` — parsed components;
    * ``.pinned_ips`` — every address the host resolved to, each one checked.
    """

    __slots__ = ("url", "host", "port", "scheme", "pinned_ips")

    def __init__(self, url: str, *, host: str, port: Optional[int], scheme: str, pinned_ips: List[str]):
        self.url = url
        self.host = host
        self.port = port
        self.scheme = scheme
        self.pinned_ips = list(pinned_ips)

    def __str__(self) -> str:
        return self.url

    def __eq__(self, other: object) -> bool:
        if isinstance(other, PinnedURL):
            return self.url == other.url and self.pinned_ips == other.pinned_ips
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self.url, tuple(self.pinned_ips)))

    def __repr__(self) -> str:
        return f"PinnedURL({self.url!r}, pinned_ips={self.pinned_ips!r})"


def validate_url(url: str, resolver: Optional[Resolver] = None, *, what: str = "URL",
                 resolve: bool = True, allow: Optional[OperatorAllowance] = None) -> PinnedURL:
    """Check ``url`` and return a ``PinnedURL``, or raise ``SSRFError``.

    http(s) only, a host, and every address the host reaches checked (see ``addresses``).
    ``resolver`` replaces DNS (tests); ``resolve=False`` checks the URL as written — scheme, literal address, host name —
    without a lookup, for a WRITE that only stores the URL (the fetch that follows resolves and
    pins). ``what`` names the URL in the message the person sees. ``allow`` is an operator's
    allowance for this kind of fetch, never a user's (see ``OperatorAllowance``). The answer's ``.url`` is
    the text that was checked: ``url`` without the white space around it."""
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise SSRFError(f"{what} is not a valid URL") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise SSRFError(f"{what} must use http or https scheme")
    host = (parts.hostname or "").lower()
    if not host:
        raise SSRFError(f"{what} must have a valid hostname")
    if resolve:
        ips = checked(host, resolver, what, allow)
    else:
        literal = literal_address(host)
        if literal is not None:
            refused = is_blocked_ip(literal) and not (allow and allow.admits_ip(literal))
        else:
            refused = is_blocked_hostname(host) and not (allow and allow.admits_host(host))
        if refused:
            raise SSRFError(f"{what} cannot target internal or private networks")
        ips = [str(literal)] if literal is not None else []
    return PinnedURL(url, host=host, port=port, scheme=parts.scheme.lower(), pinned_ips=ips)


def validate_webhook_url(url: str, resolver: Optional[Resolver] = None) -> PinnedURL:
    """``validate_url`` for a customer webhook destination."""
    return validate_url(url, resolver, what="Webhook URL")


def revalidate_at_connect(hostname: str, resolver: Optional[Resolver] = None,
                          allow: Optional[OperatorAllowance] = None) -> List[str]:
    """Re-resolve and re-check ``hostname`` at the moment of dialling; the checked address(es)."""
    return checked((hostname or "").lower(), resolver, "URL", allow)


def checked(host: str, resolver: Optional[Resolver], what: str,
            allow: Optional[OperatorAllowance] = None) -> List[str]:
    """The address(es) ``host`` is dialled at, every one checked — or ``SSRFError``. ``allow`` is
    an operator's allowance for this kind of fetch (see ``OperatorAllowance``); ``None`` is the
    rule with no exception."""
    refused = f"{what} cannot target internal or private networks"
    literal = literal_address(host)
    if literal is not None:
        if is_blocked_ip(literal) and not (allow and allow.admits_ip(literal)):
            raise SSRFError(refused)
        return [str(literal)]
    if is_blocked_hostname(host) and not (allow and allow.admits_host(host)):
        raise SSRFError(refused)
    ips = (resolver or resolve_host)(host)
    if not ips:
        raise HostUnresolvedError(f"{what} hostname could not be resolved")
    if any(is_blocked_ip(ip) and not (allow and allow.admits_ip(ip, host=host)) for ip in ips):
        raise SSRFError(refused)
    return [str(literal_address(ip)) for ip in ips]

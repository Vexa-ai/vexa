"""Reading an address a stranger named.

Only https on its usual port, and only an address on the open internet: never this machine, our own network, or the place where a cloud
keeps the keys of a machine. The name is looked up here once, every address it has must be public, and the connection goes to the one that was
looked at: asked twice, a name could answer otherwise the second time. A redirect is followed only by whoever asks for it, and where it leads is
looked at like the first address. No cookie, no key and no login goes along.
"""

import contextlib
import http.client
import ipaddress
import socket
import threading
import time
import urllib.parse

from core.api.request import outside, refusal

ONE_WAIT = 10.0             # seconds for one wait at the other side: who says nothing for so long will not answer. The whole has its own limit
TURNS_OFF = (301, 302, 303, 307, 308)
PIECE = 1 << 16             # bytes read at once, so that the time is looked at in between
NAME = "Mozilla/5.0 (compatible; brain/1.0)"        # many sites answer only what calls itself so

# What Python's `is_global` lets through, or did in some version, and is not the open internet
NOT_PUBLIC = [ipaddress.ip_network(net) for net in (
    "100.64.0.0/10",                        # shared by the customers of a provider
    "169.254.0.0/16",                       # this link; a cloud keeps its keys here
    "192.0.0.0/24", "2001::/23",            # kept for protocols
    "192.88.99.0/24", "2002::/16",          # IPv6 carried in IPv4
    "198.18.0.0/15",                        # for measuring
    "::/8",                                 # this machine, and IPv4 written as IPv6 or behind it
    "2001:db8::/32", "3fff::/20",           # for examples
    "5f00::/16", "fc00::/7", "fe80::/10", "fec0::/10")]     # one's own network
IPV4_INSIDE = (0x00005EFE, 0x01005EFE, 0x02005EFE, 0x03005EFE)      # an IPv6 address whose end is an IPv4 one (ISATAP)


def get_public(address: str, most: int, seconds: float, takes: str = "application/json", turns: int = 0) -> tuple[int, bytes]:
    """Reads only; only a public address; with a limit of size and time: the status and the body. turns: how many redirects it follows; the time is for
    all of them together."""
    sockets = _Sockets(seconds)
    try:
        while True:
            host, ip, target = _looked_at(address)
            headers = {"Host": "[%s]" % host if ":" in host else host, "User-Agent": NAME, "Accept": takes, "Accept-Encoding": "identity"}
            # to look up the name takes time too, and nothing can cut that off: so what is left is asked for after it
            status, got, answer = outside.outside().web.get(ip, host, target, headers, min(ONE_WAIT, sockets.left()), sockets.hold)
            if not turns or status not in TURNS_OFF or not got.get("location"): break
            address, turns = _next(address, got["location"]), turns - 1
        if _length(got) > most: raise _too_big(most)
        return status, _body(answer, sockets, most)
    except (OSError, http.client.HTTPException) as error:
        raise refusal.Refusal(503, "no_answer", "Nobody answered at this address, or too slowly.") from error
    finally: sockets.close()


def is_public(address: str) -> bool:
    """Only for an address in numbers. Anything else is not public."""
    try: ip = ipaddress.ip_address(address)
    except ValueError: return False
    if ip.version == 6 and ip.ipv4_mapped: ip = ip.ipv4_mapped
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified: return False
    if ip.version == 6 and (int(ip) >> 32) & 0xFFFFFFFF in IPV4_INSIDE: return False
    return not any(ip in net for net in NOT_PUBLIC if net.version == ip.version)


class _Sockets:
    """Shuts every socket once the time is over, also one that comes later. A side that sends a byte at a time never runs into ONE_WAIT."""

    def __init__(self, seconds):
        self.until, self.over, self.held = time.monotonic() + seconds, False, []
        self.timer = threading.Timer(seconds, self._shut_all)
        self.timer.daemon = True
        self.timer.start()

    def left(self) -> float:
        if self.over or time.monotonic() >= self.until: raise TimeoutError
        return self.until - time.monotonic()

    def hold(self, one) -> None:
        self.held.append(one)           # first this and then the look; _shut_all does it the other way round, so none slips through
        if self.over:
            _shut(one)
            raise TimeoutError

    def _shut_all(self):
        self.over = True
        for one in list(self.held): _shut(one)

    def close(self):
        self.timer.cancel()
        for one in self.held: one.close()


def _looked_at(address):
    """The host, the one address in numbers to go to, and what to ask it for."""
    try:
        parts = urllib.parse.urlsplit(address.strip())
        host, port = (parts.hostname or "").rstrip("."), parts.port
    except (ValueError, AttributeError) as error: raise _not_public() from error
    if len(address) > 2000 or not address.isascii() or parts.scheme != "https" or port not in (None, 443): raise _not_public()
    if parts.username or parts.password or not host: raise _not_public()
    try: found = [str(ipaddress.ip_address(host))]
    except ValueError:
        try: found = outside.outside().web.addresses(host)
        except UnicodeError as error: raise _not_public() from error
        except OSError as error: raise refusal.Refusal(503, "no_answer", "This name was not found.") from error
    if not found or not all(is_public(ip) for ip in found): raise _not_public()
    return host, found[0], (parts.path or "/") + ("?" + parts.query if parts.query else "")


def _next(address, location):
    """Where it leads, written out in full."""
    try: return urllib.parse.urljoin(address, location)
    except ValueError as error: raise _not_public() from error


def _length(got):
    """What it says of its length; 0 when that is no number. The body is counted all the same."""
    try: return int(got.get("content-length", 0))
    except ValueError: return 0


def _body(answer, sockets, most):
    body = bytearray()
    while piece := answer.read1(min(PIECE, most + 1 - len(body))):
        body += piece
        if len(body) > most: raise _too_big(most)
        sockets.left()
    sockets.left()              # also when it was shut: half a body is no answer
    return bytes(body)


def _shut(one):
    """Whoever reads from it gets an end at once."""
    with contextlib.suppress(OSError): one.shutdown(socket.SHUT_RDWR)      # closed already


def _not_public(): return refusal.Refusal(400, "not_public", "Only a public https address can be read.")


def _too_big(most): return refusal.Refusal(413, "too_big", "This is longer than %d bytes." % most)

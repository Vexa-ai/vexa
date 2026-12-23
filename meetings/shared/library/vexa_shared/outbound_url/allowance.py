"""The one exception, and only an operator can make it: internal hosts or networks that one kind of fetch may
reach, such as calendar feeds inside a company. It never admits loopback or cloud metadata."""
from __future__ import annotations

import ipaddress
import re
from typing import List, Optional, Union

from vexa_shared.outbound_url.addresses import (BLOCKED_HOSTNAMES, IPAddress, embedded_ipv4,
                                                 literal_address)

#: What no allowance can admit, whatever an operator writes: the addresses that reach this host or
#: its cloud rather than another machine on the corporate network.
_NEVER_ALLOWED_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "100.100.100.200/32", "224.0.0.0/4",
    "240.0.0.0/4", "::/128", "::1/128", "fe80::/10", "fd00:ec2::254/128", "ff00::/8",
))

_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def is_never_allowed_ip(addr: Union[str, IPAddress]) -> bool:
    """True for an address no ``OperatorAllowance`` may admit (loopback, link-local and cloud
    metadata, unspecified, multicast, reserved) — read through every IPv4 address it carries."""
    ip = addr if isinstance(addr, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else literal_address(str(addr))
    if ip is None:
        return True
    if ip.version == 6 and any(is_never_allowed_ip(v4) for v4 in embedded_ipv4(ip)):
        return True
    return any(ip.version == net.version and ip in net for net in _NEVER_ALLOWED_NETWORKS)


class OperatorAllowance:
    """Internal hosts and networks an OPERATOR has named for one kind of fetch.

    * ``hosts`` — exact host names (lowercase, no wildcard). A listed name may be a single label and
      may resolve to private addresses; it may never resolve to a never-allowed one.
    * ``networks`` — IP networks whose addresses may be reached, by literal or by a resolved name.

    Built only by ``parse_allowance`` from deployment configuration. An empty allowance admits
    nothing, which is the same as passing none."""

    __slots__ = ("hosts", "networks")

    def __init__(self, hosts=(), networks=()):
        self.hosts = frozenset(h.lower() for h in hosts)
        self.networks = tuple(networks)

    def __bool__(self) -> bool:
        return bool(self.hosts or self.networks)

    def __repr__(self) -> str:
        return f"OperatorAllowance(hosts={sorted(self.hosts)!r}, networks={[str(n) for n in self.networks]!r})"

    def admits_host(self, host: str) -> bool:
        return (host or "").strip().rstrip(".").lower() in self.hosts

    def admits_ip(self, addr: Union[str, IPAddress], *, host: str = "") -> bool:
        """May a connection to ``addr`` (reached through ``host``, when one was named) go ahead?"""
        ip = addr if isinstance(addr, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else literal_address(str(addr))
        if ip is None or is_never_allowed_ip(ip):
            return False
        if host and self.admits_host(host):
            return True
        return any(ip.version == net.version and ip in net for net in self.networks)


def parse_allowance(raw: Optional[str], *, what: str = "allowance") -> OperatorAllowance:
    """Parse an operator's comma- or space-separated list of host names and IP networks (CIDR, or
    a single address) into an ``OperatorAllowance``, or raise ``ValueError`` naming the bad entry.

    Refused: a wildcard, a URL or port, a malformed name, ``localhost``/``*.localhost`` and the cloud
    metadata names, a network with host bits set, and any network that overlaps a never-allowed
    range (so ``0.0.0.0/0``, ``127.0.0.0/8`` and ``169.254.0.0/16`` cannot be listed). ``what``
    names the setting in the message. Empty or ``None`` → an empty allowance."""
    hosts: List[str] = []
    networks: list = []
    for entry in re.split(r"[\s,]+", (raw or "").strip()):
        if not entry:
            continue
        item = entry.lower().rstrip(".")
        if "/" in item or ":" in item or re.fullmatch(r"[0-9.]+", item):
            try:
                net = ipaddress.ip_network(item, strict=True)
            except ValueError:
                raise ValueError(f"{what}: {entry!r} is not an IP network (write it as a CIDR with no "
                                 "host bits, such as 10.20.0.0/16, or a single address)") from None
            if any(net.version == bad.version and net.overlaps(bad) for bad in _NEVER_ALLOWED_NETWORKS):
                raise ValueError(f"{what}: {entry!r} overlaps loopback, link-local (cloud metadata), "
                                 "unspecified, multicast or reserved addresses, which are never allowed")
            networks.append(net)
            continue
        if "*" in item or any(c in item for c in ":/@?#[]"):
            raise ValueError(f"{what}: {entry!r} must be an exact host name or an IP network — no "
                             "wildcard, scheme, port or path")
        if item in BLOCKED_HOSTNAMES or item.endswith(".localhost") or item == "localhost":
            raise ValueError(f"{what}: {entry!r} names this host or a cloud metadata service and is "
                             "never allowed")
        if len(item) > 253 or not all(_HOST_LABEL.fullmatch(label) for label in item.split(".")):
            raise ValueError(f"{what}: {entry!r} is not a valid host name")
        hosts.append(item)
    return OperatorAllowance(hosts, networks)

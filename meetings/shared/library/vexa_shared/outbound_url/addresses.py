"""Which address a socket would reach, and which are refused. An IPv6 address can carry an IPv4 one; both
are read and either being refused refuses the address."""
from __future__ import annotations

import ipaddress
import re
import socket
from typing import Callable, List, Optional, Union

IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

Resolver = Callable[[str], List[str]]

_BLOCKED_IPV4_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8",          # this network; 0.0.0.0 is the unspecified address
    "10.0.0.0/8",         # private
    "100.64.0.0/10",      # shared address space (CGNAT; also a cloud metadata address)
    "127.0.0.0/8",        # loopback
    "169.254.0.0/16",     # link-local, including cloud metadata 169.254.169.254
    "172.16.0.0/12",      # private
    "192.0.0.0/24",       # IETF protocol assignments
    "192.0.2.0/24",       # documentation
    "192.88.99.0/24",     # 6to4 relay anycast
    "192.168.0.0/16",     # private
    "198.18.0.0/15",      # benchmarking
    "198.51.100.0/24",    # documentation
    "203.0.113.0/24",     # documentation
    "224.0.0.0/4",        # multicast
    "240.0.0.0/4",        # reserved, including 255.255.255.255
))

_BLOCKED_IPV6_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "::/128",             # unspecified
    "::1/128",            # loopback
    "64:ff9b:1::/48",     # local-use IPv4/IPv6 translation
    "100::/64",           # discard-only
    "2001::/23",          # IETF protocol assignments, including Teredo 2001::/32
    "2001:db8::/32",      # documentation
    "3fff::/20",          # documentation
    "5f00::/16",          # segment routing SIDs
    "fc00::/7",           # unique local, including cloud metadata fd00:ec2::254
    "fe80::/10",          # link-local
    "fec0::/10",          # site-local
    "ff00::/8",           # multicast
))

#: ``::/8`` holds the mapped, compatible and translated forms (each checked through the IPv4 address
#: it carries). Anything else in it is reserved and refused.
_IPV6_RESERVED_LOW = ipaddress.ip_network("::/8")
_IPV4_COMPATIBLE = ipaddress.ip_network("::/96")

_IPV4_TRANSLATED = ipaddress.ip_network("::ffff:0:0:0/96")

_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")

_ISATAP_IDS = (0x00005EFE, 0x01005EFE, 0x02005EFE, 0x03005EFE)

BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "metadata",
    "metadata.google.internal",
    "metadata.goog",
    "metadata.amazonaws.com",
    "instance-data",
    "instance-data.ec2.internal",
})

#: What a resolver may read as an IPv4 address in the classic ``inet_aton`` forms: up to four
#: decimal, octal or hex parts. Read here so a stub resolver and the real one agree.
_NUMERIC_V4 = re.compile(r"(?:0x[0-9a-f]*|[0-9]+)(?:\.(?:0x[0-9a-f]*|[0-9]+)){0,3}")


def embedded_ipv4(ip: IPAddress) -> List[ipaddress.IPv4Address]:
    """Every IPv4 address ``ip`` carries — what a socket dialled at it would reach. ``[]`` for an
    IPv4 address or an IPv6 address that carries none."""
    if ip.version == 4:
        return []
    out: List[ipaddress.IPv4Address] = []
    low32 = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.ipv4_mapped is not None:
        out.append(ip.ipv4_mapped)
    elif ip in _IPV4_TRANSLATED:
        out.append(low32)
    elif ip in _IPV4_COMPATIBLE and int(ip) > 1:          # not :: and not ::1
        out.append(low32)
    if ip in _NAT64_WELL_KNOWN:
        out.append(low32)
    if ip.sixtofour is not None:
        out.append(ip.sixtofour)
    if ip.teredo is not None:
        out.extend(ip.teredo)                              # (server, client)
    if (int(ip) >> 32) & 0xFFFFFFFF in _ISATAP_IDS:
        out.append(low32)
    return out


def literal_address(text: str) -> Optional[IPAddress]:
    """``text`` as an address, or None — including the numeric forms a resolver reads as IPv4."""
    t = (text or "").strip().strip("[]")
    try:
        return ipaddress.ip_address(t)
    except ValueError:
        pass
    if _NUMERIC_V4.fullmatch(t.lower()):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(t))
        except (OSError, ValueError):
            return None
    return None


def is_blocked_ip(addr: Union[str, IPAddress]) -> bool:
    """True when a socket dialled at ``addr`` would reach an address this module refuses. Anything
    that is not an address is refused: unreadable is not the same as safe."""
    ip = addr if isinstance(addr, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else literal_address(str(addr))
    if ip is None:
        return True
    if ip.version == 4:
        return any(ip in net for net in _BLOCKED_IPV4_NETWORKS)
    carried = embedded_ipv4(ip)
    if any(is_blocked_ip(v4) for v4 in carried):
        return True
    if any(ip in net for net in _BLOCKED_IPV6_NETWORKS):
        return True
    return ip in _IPV6_RESERVED_LOW and not carried


def is_blocked_hostname(hostname: str) -> bool:
    """True for a name that can only name this deployment: ``localhost`` (and ``*.localhost``), a
    cloud metadata name, or a single label."""
    host = (hostname or "").strip().rstrip(".").lower()
    if not host:
        return True
    if host in BLOCKED_HOSTNAMES or host.endswith(".localhost"):
        return True
    return "." not in host and literal_address(host) is None


def resolve_host(hostname: str) -> List[str]:
    """Every address ``hostname`` resolves to (``[]`` when it does not)."""
    try:
        results = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, OSError, UnicodeError):
        return []
    ips: List[str] = []
    for (_, _, _, _, sockaddr) in results:
        addr = str(sockaddr[0]).split("%", 1)[0]
        if addr and addr not in ips:
            ips.append(addr)
    return ips

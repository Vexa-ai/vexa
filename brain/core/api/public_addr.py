"""Whether an address is on the open internet: the one test for every outbound call to a host a caller named (fetch.py, mcpauth.py).

It judges the address a socket would be dialled at, so it takes what the resolver answered, in any spelling the standard library reads.
An IPv4-mapped address (::ffff:a.b.c.d) is judged as the IPv4 address it carries. Every other IPv6 form that carries or leads to an IPv4
address is refused outright, a public address inside included, since the network may route it to the address inside: 6to4, Teredo, both
NAT64 prefixes and ISATAP. The ranges are written out, although the standard library knows most of them, because its answer for several
(6to4, site-local, the documentation and segment-routing ranges) differs between Python versions."""
import ipaddress

REFUSED = [ipaddress.ip_network(n) for n in (
    "100.64.0.0/10",      # shared address space
    "169.254.0.0/16",     # link-local, cloud metadata included
    "192.0.0.0/24",       # protocol assignments
    "192.88.99.0/24",     # 6to4 relays
    "198.18.0.0/15",      # benchmarking
    "::/8",               # unspecified, loopback, IPv4-compatible and -translated (a mapped one is IPv4 by then)
    "64:ff9b::/96", "64:ff9b:1::/48",   # NAT64
    "2001::/23",          # protocol assignments, Teredo included
    "2001:db8::/32", "3fff::/20",       # documentation
    "2002::/16",          # 6to4
    "5f00::/16",          # segment routing
    "fc00::/7", "fe80::/10", "fec0::/10")]   # unique local, link-local, site-local
ISATAP = (0x00005EFE, 0x01005EFE, 0x02005EFE, 0x03005EFE)   # the third 32 bits of an IPv6 address whose last 32 are an IPv4 address


def public(addr):
    """True only for an address on the open internet; False for anything else, text that is no address included"""
    try: a = ipaddress.ip_address(addr)
    except ValueError: return False
    if a.version == 6 and a.ipv4_mapped: a = a.ipv4_mapped
    if not a.is_global or a.is_multicast or a.is_reserved or a.is_loopback or a.is_link_local or a.is_private or a.is_unspecified: return False
    if a.version == 6 and (int(a) >> 32) & 0xFFFFFFFF in ISATAP: return False
    return not any(a in n for n in REFUSED if n.version == a.version)

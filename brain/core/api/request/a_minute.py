"""How many times a minute, on account of whom. Counted in this process; with several, that many times more."""

import ipaddress
import threading

from core.api.request.outside import outside
from core.api.request.refusal import Refusal

MINUTE = 60
MOST_COUNTED = 100000       # of one kind, some 20 MB. Then nobody new of that kind is let through: to forget one would lift its limit
LOCK = threading.RLock()
COUNTED: dict = {}          # what -> who -> when, in the last minute; whoever came last stands last


def too_often(what: str, who: str, most: int) -> None:
    """One more try of theirs. Each kind of count has a place of its own, so that no stranger can fill the place of those who sign in."""
    with LOCK:
        full = is_full(what, who, most)
        if not full: count(what, who)
    if full: raise Refusal(429, "too_often", "Too many tries. Wait a minute.", until=int(outside().clock()) + MINUTE)


def is_full(what: str, who: str, most: int) -> bool:
    now = outside().clock()
    with LOCK:
        counted = COUNTED.setdefault(what, {})
        while counted and next(iter(counted.values()))[-1] <= now - MINUTE: del counted[next(iter(counted))]       # the first ones are those that came longest ago
        lately = [at for at in counted.get(who, ()) if at > now - MINUTE]
        return len(lately) >= most or not lately and len(counted) >= MOST_COUNTED


def count(what: str, who: str) -> None:
    now = outside().clock()
    with LOCK:
        counted = COUNTED.setdefault(what, {})
        counted[who] = [*(at for at in counted.pop(who, ()) if at > now - MINUTE), now]


def place_of(came_from: str) -> str:
    """From where somebody asks. One household has 2^64 addresses of IPv6, so there the first half counts."""
    try: ip = ipaddress.ip_address(came_from)
    except ValueError: return came_from
    if ip.version == 4: return str(ip)
    return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))

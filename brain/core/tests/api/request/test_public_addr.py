"""public_addr.public over a table of addresses, and both places that ask it: fetch.check (a step's fetch) and mcpauth._cimd_addrs (a
client's metadata document). Each place refuses a host as soon as one of its answers leads inside, asks the resolver once, and connects
to an address it checked, so a later answer changes nothing. No network: the resolver and the socket are stand-ins, but for hosts that
are numbers, which the system's own resolver reads without one."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import auth_clients
from core.api.request import public_address
from core.api.runs import open_web
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, socket, sys

bad = []
def check(name, ok, got=None):
    if not ok: bad.append(name)
    if not ok: print("FAIL", name, "::", got)

OPEN = ["8.8.8.8", "93.184.216.34", "2606:4700:4700::1111", "2a00:1450:4001:81b::200e", "::ffff:8.8.8.8", "::ffff:808:808"]
INSIDE = ["127.0.0.1", "127.8.9.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "0.1.2.3", "224.0.0.1",
          "240.0.0.1", "255.255.255.255", "198.18.0.1", "192.0.0.9", "192.0.2.1", "192.88.99.1",
          "::", "::1", "fe80::1", "fe80::1%1", "fc00::1", "fd00:ec2::254", "fec0::1", "fec0::1%1", "ff02::1", "2001:db8::1", "3fff::1", "5f00::1", "100::1",
          "::ffff:127.0.0.1", "::ffff:7f00:1", "0:0:0:0:0:ffff:a9fe:a9fe", "::ffff:169.254.169.254",       # mapped
          "::127.0.0.1", "::ffff:0:127.0.0.1", "::a9fe:a9fe",                                              # compatible, translated
          "2002:7f00:1::", "2002:a00:5::1", "2002:a9fe:a9fe::", "2002:808:808::",                          # 6to4
          "2001:0:4136:e378:8000:63bf:3fff:fdd2", "2001::1",                                               # Teredo
          "64:ff9b::127.0.0.1", "64:ff9b::a9fe:a9fe", "64:ff9b::808:808", "64:ff9b:1::a00:1",              # NAT64
          "2606:4700::5efe:10.0.0.1", "2606:4700::200:5efe:a9fe:a9fe"]                                     # ISATAP
NOT = ["", "not-an-ip", "8.8.8.8/32", "8.8.8", "[::1]", " 8.8.8.8", None]

real = socket.getaddrinfo; asked = []
def answers(*lists):
    """the resolver answers the first list, then the next"""
    left = list(lists); asked.clear()
    def f(host, port, *a, **k):
        asked.append(host); now = left.pop(0) if len(left) > 1 else left[0]
        return [(0, 0, 0, "", (x, port)) for x in now]
    socket.getaddrinfo = f
def by_fetch(host="host.example"):
    try: return open_web.check("https://%s/x" % host)[1]
    except open_web.Blocked: return None
def by_auth(host="host.example"): return auth_clients._cimd_addrs("https://%s/x" % host)

for a in OPEN + INSIDE + NOT:
    want = a in OPEN
    for name, f in (("public_addr", public_address.public), ("fetch", open_web.public), ("mcpauth", auth_clients.public)):
        check("%s: %r is %s" % (name, a, want), f(a) is want, f(a))
for a in OPEN:
    answers([a]); check("fetch goes to %s" % a, by_fetch() == a); check("mcpauth goes to %s" % a, by_auth() == [a])
for a in INSIDE:
    answers([a]); check("a host at %s is refused by both" % a, by_fetch() is None and by_auth() is None)
    answers(["8.8.8.8", a]); check("a host at a public address and at %s is refused by both" % a, by_fetch() is None and by_auth() is None)
    if ":" in a and "%" not in a: check("the literal [%s] is refused by fetch" % a, by_fetch("[%s]" % a) is None)

# an answer that changes: one question to the resolver, and the socket opened to the address that was checked
class Dialled(Exception): pass
dial = []
def connect(addr, *a, **k): dial.append(addr[0]); raise Dialled()
real_connect = socket.create_connection; socket.create_connection = connect
answers(["93.184.216.34"], ["127.0.0.1"])
try: open_web.get("https://host.example/x")
except Exception: pass
check("fetch: a second answer is never asked for", asked == ["host.example"] and dial == ["93.184.216.34"], (asked, dial))
dial.clear(); answers(["93.184.216.34"], ["127.0.0.1"]); auth_clients.CIMD_CACHE.clear(); auth_clients.cimd("https://host.example/x")
check("mcpauth: a second answer is never asked for", asked == ["host.example"] and dial == ["93.184.216.34"], (asked, dial))
socket.create_connection = real_connect; socket.getaddrinfo = real

# hosts that are numbers: the system's resolver reads them as addresses, with no network
for h in ("2130706433", "0x7f000001", "127.1", "0x7f.1", "2852039166"):
    check("the host %s is refused by both" % h, by_fetch(h) is None and by_auth(h) is None)
check("0177.0.0.1 is refused where the resolver reads it as octal, else gone to as 177.0.0.1", by_fetch("0177.0.0.1") in (None, "177.0.0.1"), by_fetch("0177.0.0.1"))

print("public_addr: %s, %d addresses at both places" % ("FAIL %d" % len(bad) if bad else "PASS", len(OPEN + INSIDE + NOT)))
sys.exit(1 if bad else 0)

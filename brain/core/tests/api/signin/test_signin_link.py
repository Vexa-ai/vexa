"""Sign-in by link (signin/link.py, config.cfg_link): the settings it starts with and refuses, and the link itself: sealed under its own
key, bound to this site's generation, expiring, and refused when changed. Offline: no database, no brain-api.
  python3 core/tests/api/signin/test_signin_link.py"""

import os
import sys
import tempfile
import time
import types
import urllib.parse

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.signin import config
from core.api.signin import link
from core.api.signin import sealed_values

FAILED = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok: FAILED.append(what)


def refused(env):
    try: config.configure(env)
    except SystemExit as e: return str(e)
    return None


TMP = tempfile.mkdtemp(prefix="link-test-")
KEY = os.path.join(TMP, "session.key"); open(KEY, "wb").write(os.urandom(32))
OTHER = os.path.join(TMP, "other.key"); open(OTHER, "wb").write(os.urandom(32))
ON = {"BRAIN_SIGNIN_LINK": "1", "PANEL_ORIGIN": "https://brain.example.test", "BRAIN_SESSION_KEY_FILE": KEY, "BRAIN_SESSION_EPOCH": "1"}

cfg = config.configure(ON)
check(bool(cfg) and cfg["link"] and cfg["client_id"] is None and cfg["allow"] == [] and not cfg["open"] and cfg["added"] == {},
      "BRAIN_SIGNIN_LINK=1 alone: sign-in is on, by link, with no provider, list or open sign-in")
check(config.configure({"PANEL_ORIGIN": "https://brain.example.test"}) is None, "unset: sign-in stays off, as before")
check(refused(dict(ON, BRAIN_GOOGLE_CLIENT_ID="cid")) is not None, "refused together with Google sign-in")
check(refused(dict(ON, BRAIN_SIGNIN_PROVIDERS="[]")) is not None, "refused together with an added provider")
check(refused(dict(ON, BRAIN_OPEN_SIGNIN="1")) is not None, "refused together with open sign-in")
check(refused({k: v for k, v in ON.items() if k != "BRAIN_SESSION_KEY_FILE"}) is not None, "refused without a session key file")
check(refused(dict(ON, PANEL_ORIGIN="http://brain.example.test")) is not None, "refused at plain http outside loopback")
check(refused(dict(ON, BRAIN_SIGNIN_LINK="yes")) is not None, "refused for a value that is not 0 or 1")

url, x = link.make(cfg, "Ada@Example.test")
u = urllib.parse.urlsplit(url)
check(url.startswith("https://brain.example.test" + link.PATH + "?t="), "the link is on this site's own path")
check(0 < x - time.time() <= link.LINK_SECONDS, "it ends within %d s" % link.LINK_SECONDS)
q = urllib.parse.parse_qs(u.query)
t = link.read(cfg, q)
check(bool(t) and t["e"] == "ada@example.test" and len(t["j"]) >= 20, "read back: the address, lower case, and a random use id")
check("ada" not in q["t"][0], "the address is not readable in the link without the key")
check(link.read(dict(cfg, k_session=b"x" * 32), q) is None, "a link sealed under another key is not ours")
check(sealed_values.unseal(cfg["k_session"], q["t"][0]) is None, "a link is never a session: the session key does not open it")
check(link.read(dict(cfg, gen="another"), q) is None, "a link of another generation (a new epoch or key) is not ours")
raw, sig = q["t"][0].split(".")
check(link.read(cfg, {"t": [raw + "." + sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB")]}) is None, "a changed link is not ours")
other = config.configure(dict(ON, BRAIN_SESSION_KEY_FILE=OTHER))
check(link.read(other, q) is None, "another brain's key does not open it")
for bad in ("", "two@a.test three@b.test", "no-at-sign", "a@b", "x" * 250 + "@example.test"):
    try: link.make(cfg, bad); check(False, "refused: %r" % bad)
    except ValueError: check(True, "refused: %r" % bad[:40])
try: link.make(None, "ada@example.test"); check(False, "refused while sign-in by link is off")
except ValueError: check(True, "refused while sign-in by link is off")

op = "018bcfe5-6801-7382-8dcc-509a6f75849b"
p = link.link_person(op, "Ada@example.test")
check(p == link.link_person(op, "ada@example.test") and p != link.link_person(op, "bob@example.test"), "one person per address")
s = {"p": p, "e": "ada@example.test", "m": "a", "lk": 1}
check(link.live(cfg, s, op), "a session it opened lives while link sign-in is on")
check(not link.live(dict(cfg, link=False), s, op), "and ends when it is off")
check(not link.live(cfg, dict(s, e="bob@example.test"), op), "it stands for its own address only")
check(not link.live(cfg, dict(s, p=op), op), "nobody signs in as the install root")

# the page a link opens, and every answer at its path, is kept by no cache: its address holds the credential until it is used
class H:
    command, sent = "GET", []
    def send(s, st, body=None, raw=None, ctype=None, headers=None): s.sent.append((st, dict(headers or [])))
used0, link.used = link.used, lambda person, t: False
h = H(); link.redeem(cfg, h, q); h2 = H(); h2.sent = []; link.redeem(cfg, h2, {"t": ["not-ours"]})
link.used = used0
check(h.sent and h.sent[0][0] == 200 and h.sent[0][1].get("Cache-Control") == "no-store", "the link's page is answered no-store")
check(h2.sent and h2.sent[0][0] == 403 and h2.sent[0][1].get("Cache-Control") == "no-store", "...and so is a refusal at the link's path")

# the session door's own answers at the link's path: a wrong method, sign-in by link off, another site's Origin
from core.api.signin import session
class Hd(dict):
    def get(s, k, d=None): return dict.get(s, k, d)
class H2:
    def __init__(s, cmd): s.command, s.headers, s.sent, s.close_connection = cmd, Hd(), [], False
    def send(s, st, body=None, raw=None, ctype=None, headers=None): s.sent.append((st, dict(headers or [])))
saved = (session.strict, session.same_site_write, config.CFG)
session.strict = lambda h: None; session.same_site_write = lambda cfg, h: False
for name, cmd, c in (("a wrong method", "PUT", cfg), ("sign-in by link off", "GET", dict(cfg, link=False)), ("another site's Origin", "POST", cfg)):
    config.CFG = c; h = H2(cmd)
    try: session.answer(h, cmd, link.PATH, {})
    except Exception as e: h.sent.append(("raised %s" % type(e).__name__, {}))
    check(h.sent and h.sent[0][1].get("Cache-Control") == "no-store", "at the link's path, %s: answered no-store (%s)" % (name, h.sent[:1]))
session.strict, session.same_site_write, config.CFG = saved

# the press, with the headers a browser sends: a form's post carries the Origin its page's Referrer-Policy leaves it, "null" under
# no-referrer (Fetch, "append a request Origin header"), so the policy is read from the page as served, never assumed
def answered(cmd, headers=()):
    h = H2(cmd); h.headers = Hd(headers); h.path = link.PATH; h.headers.keys = lambda: []; h.headers.get_all = lambda k: None
    session.answer(h, cmd, link.PATH, q)
    return h.sent[0]
def press(policy, site="same-origin"):
    origin = "null" if policy == "no-referrer" else cfg["origin"]
    return answered("POST", {"Origin": origin, "Sec-Fetch-Site": site, "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})[0]
stood = (link.used, link.use, link.new_account, link.admit.after_erase, link.admit.records_keys.OPERATOR, config.CFG)
link.used = link.use = lambda person, t: False
link.new_account = types.SimpleNamespace(new_person=lambda p: False, own_nodes=lambda p: True, account_nodes=lambda p: None)
link.admit.after_erase = lambda p: p; link.admit.records_keys.OPERATOR = op; config.CFG = cfg
st, page = answered("GET")
check(st == 200 and page.get("Referrer-Policy") == "same-origin", "the link's page keeps this site's Origin on its own form's post")
check(press(page.get("Referrer-Policy")) == 303, "the button of the page as served signs in")
check(press("no-referrer") == 403, "a page under no-referrer could not: its post says Origin null")
check(press(page.get("Referrer-Policy"), "cross-site") == 403, "a post marked cross-site is refused")
check(answered("POST", {"Origin": "https://other.example.test"})[0] == 403, "and so is another site's")
check(answered("POST", {"Origin": cfg["origin"]})[1].get("Referrer-Policy") == "no-referrer", "the answer to the press sends no referrer on")
link.used, link.use, link.new_account, link.admit.after_erase, link.admit.records_keys.OPERATOR, config.CFG = stood

print("%d failed" % len(FAILED))
sys.exit(1 if FAILED else 0)

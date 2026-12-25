"""The settings of the sign-in, read at start, one refusal for each that is wrong."""

import hashlib
import hmac
import json
import os
import re
import secrets
import urllib.parse
import uuid

from core.api.signin import own_delete
from core.api.signin import provider
from core.api.signin import end_to_end_person

CFG = None   # configure()'s answer; None: sign-in is off

PROVIDER = None                  # the one provider (provider.P), its declaration read at import (use)
AUTH_URL = TOKEN_URL = None      # the provider's own doors, pinned: the id token is trusted because it comes straight
ISS = ()                         # from its token door over TLS (OIDC Core 3.1.3.7); ISS: the issuers its id tokens may name
PICTURE = None                   # a profile picture's address: https on the provider's own image host only
LOOPBACK = ("127.0.0.1", "localhost", "::1")
PERSON_NS = uuid.UUID("5b0c1d8e-3f47-5a21-9e6d-2c8b7f4a1e90")   # subject -> person id: uuid5(PERSON_NS, "<operator>:<sub>")
LANDING = "/panel"
ORIGIN_ENV = "PANEL_ORIGIN"
LINK_ENV = "BRAIN_SIGNIN_LINK"   # 1: people sign in only by a link the operator's own command prints (link.py); no provider is set   # this site's own origin; server/app.py reads the same setting
BODY_CAP = 65536


def use(p):
    """sign in with provider p (provider.P): its doors, issuers and picture host become this module's AUTH_URL, TOKEN_URL, ISS and
    PICTURE; its environment names are read by configure()"""
    global PROVIDER, AUTH_URL, TOKEN_URL, ISS, PICTURE
    PROVIDER, AUTH_URL, TOKEN_URL, ISS = p, p.auth_url, p.token_url, p.issuers
    PICTURE = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)*\.%s/[A-Za-z0-9._~/=+%%-]{1,2000}\Z" % re.escape(p.picture_host))


use(provider.load())


def signin_path(p=None): return "/api/auth/signin/" + (p or PROVIDER).id
def callback_path(p=None): return "/api/auth/callback/" + (p or PROVIDER).id


def doors(cfg):
    """the provider these settings sign in with: the one the operator added (provider.P), else the declared one with this module's doors"""
    return cfg.get("provider") or PROVIDER._replace(auth_url=AUTH_URL, token_url=TOKEN_URL, issuers=ISS)


def every(cfg): return (cfg, *(cfg.get("added") or {}).values())   # the settings of every provider people sign in with, the declared one first


def through(cfg, tag):
    """the settings of the provider a seal names (its `i`): cfg itself when it names none, None when no provider here has that tag"""
    return cfg if tag is None else next((v for v in every(cfg)[1:] if v["tag"] == tag), None)


def issuer_of(cfg):
    """the issuer that scopes these settings' subjects: an added provider's; None for the declared one, whose ids carry none"""
    return cfg["provider"].issuers[0] if cfg.get("tag") else None


def added_path(p):
    """p is the sign-in or callback path of a provider the operator added (server/caller.py, auth_added)"""
    return bool(CFG) and any(p in (signin_path(doors(v)), callback_path(doors(v))) for v in every(CFG)[1:])


def configure(env=None):
    """-> the settings, or None when the provider's client id (its env prefix + CLIENT_ID) is unset. Any unsafe or incomplete setting
    raises SystemExit (start refused)."""
    E, V, name = (env if env is not None else os.environ).get, PROVIDER.var, PROVIDER.name
    cid = (E(V("CLIENT_ID")) or "").strip()
    link = (E(LINK_ENV) or "0").strip()
    if link not in ("0", "1"): raise SystemExit("refused: %s is 1 (sign-in by link) or 0 (off, the default)" % LINK_ENV)
    if link == "1":
        if cid or E("BRAIN_SIGNIN_PROVIDERS"): raise SystemExit("refused: %s and a sign-in provider never together: sign-in by link is for a brain with none" % LINK_ENV)
        return cfg_link(E)
    if not cid:
        for k in (V("SECRET_FILE"), V("ALLOW"), V("HD"), V("OPERATOR"), "BRAIN_SESSION_KEY_FILE", "BRAIN_OPEN_SIGNIN", "BRAIN_SIGNIN_PROVIDERS"):
            if E(k): raise SystemExit("refused: %s is set but %s is not (%s sign-in is off without it)" % (k, V("CLIENT_ID"), name))
        return None
    origin, secure, loop = cfg_origin(E, name)
    sf, hd, allow, op = cfg_people(E, V)
    stepup = cfg_stepup(E, V)
    tu = cfg_door(E, V, name, loop)
    key, gen, mgen = cfg_keys(E)
    secs = int(E("BRAIN_SESSION_SECONDS") or 12 * 3600)
    if not 300 <= secs <= 12 * 3600: raise SystemExit("refused: BRAIN_SESSION_SECONDS is 300..43200")
    opn, nodes, ra, rm, wday, wmin, bcap, bmode = cfg_open(E)
    e2e = end_to_end_person.owner_of(E)                                          # the operator's Person (BRAIN_TEST_E2E_PERSON); None: off
    delay = own_delete.delay_of(E)                                      # a person's own delete waits this long (BRAIN_DELETE_DELAY_SECONDS)
    marker = own_delete.marker_of(E)                                    # the one Person whose own record marks fast deletes; None: none
    cfg = {"e2e_owner": e2e, "delete_delay": delay, "delete_marker": marker, "open": opn in ("1", "invited"), "invited_only": opn == "invited", "open_nodes": nodes, "rate_address": ra, "rate_minute": rm,
            "writes_day": wday, "writes_minute": wmin, "open_body": bcap, "count_only": bmode == "count",
            "client_id": cid, "secret_file": sf, "origin": origin, "secure": secure, "allow": allow, "hd": hd, "op": op, "stepup": stepup,
            "token_url": tu, "gen": gen, "seconds": secs,
            "k_state": hmac.new(key, b"state", hashlib.sha256).digest(), "k_session": hmac.new(key, b"session", hashlib.sha256).digest(),
            "k_mcp": hmac.new(key, b"mcp", hashlib.sha256).digest(), "mgen": mgen,
            "k_who": hmac.new(key, b"who-attest/v1", hashlib.sha256).digest(),   # who_attest's own subkey, used for nothing else
            "session_cookie": "__Host-brain-session" if secure else "brain-session",
            "state_cookie": "__Host-brain-signin" if secure else "brain-signin",
            "owner_cookie": "__Host-brain-owner" if secure else "brain-owner"}
    return dict(cfg, added=cfg_added(E, cfg))


def cfg_link(E):
    """-> the settings of sign-in by link: this site's origin and its session key, which the command that prints a link reads too, so
    the key file is required. Nobody is admitted by a list or by open sign-in; there is no provider, no step-up and no added provider"""
    for k in ("BRAIN_OPEN_SIGNIN", "BRAIN_TEST_E2E_PERSON", "CONFIRM_ORIGIN"):
        if (E(k) or "").strip() not in ("", "0"): raise SystemExit("refused: %s is not for sign-in by link" % k)
    if not E("BRAIN_SESSION_KEY_FILE"): raise SystemExit("refused: sign-in by link needs BRAIN_SESSION_KEY_FILE (the command that prints a link reads it too)")
    origin, secure, _ = cfg_origin(E, "link")
    key, gen, mgen = cfg_keys(E)
    secs = int(E("BRAIN_SESSION_SECONDS") or 12 * 3600)
    if not 300 <= secs <= 12 * 3600: raise SystemExit("refused: BRAIN_SESSION_SECONDS is 300..43200")
    _, nodes, ra, rm, wday, wmin, bcap, bmode = cfg_open(E)
    return {"link": True, "e2e_owner": None, "delete_delay": own_delete.delay_of(E), "delete_marker": own_delete.marker_of(E),
            "open": False, "invited_only": False, "open_nodes": nodes, "rate_address": ra, "rate_minute": rm, "writes_day": wday,
            "writes_minute": wmin, "open_body": bcap, "count_only": bmode == "count", "client_id": None, "secret_file": None,
            "origin": origin, "secure": secure, "allow": [], "hd": [], "op": None, "stepup": [], "token_url": None, "gen": gen, "seconds": secs,
            "k_state": hmac.new(key, b"state", hashlib.sha256).digest(), "k_session": hmac.new(key, b"session", hashlib.sha256).digest(),
            "k_mcp": hmac.new(key, b"mcp", hashlib.sha256).digest(), "mgen": mgen,
            "k_who": hmac.new(key, b"who-attest/v1", hashlib.sha256).digest(),
            "session_cookie": "__Host-brain-session" if secure else "brain-session",
            "state_cookie": "__Host-brain-signin" if secure else "brain-signin",
            "owner_cookie": "__Host-brain-owner" if secure else "brain-owner", "added": {}}


def cfg_origin(E, name):
    """-> (origin, is loopback)"""
    origin = (E(ORIGIN_ENV) or "").rstrip("/")
    u = urllib.parse.urlsplit(origin)
    if not origin or u.scheme not in ("https", "http") or not u.hostname or u.path or u.query or u.fragment or "@" in u.netloc:
        raise SystemExit("refused: %s sign-in needs %s, this site's own origin (scheme://host[:port], nothing after it)" % (name, ORIGIN_ENV))
    loop = u.hostname in LOOPBACK
    if u.scheme != "https" and not loop: raise SystemExit("refused: %s must be https outside loopback (its cookie is a session)" % ORIGIN_ENV)
    return origin, u.scheme == "https", loop


def names(text):
    """a comma-separated setting -> its entries, lower-case, blanks dropped"""
    return [x.strip().lower() for x in (text or "").split(",") if x.strip()]


def cfg_lists(E, V):
    """-> (secret file, domains, allow-list). Both lists may be empty only where the operator says sign-in is open (BRAIN_OPEN_SIGNIN
    1 or invited): then nobody signs in through the allow-list, and no domain is this site's own"""
    opened = (E("BRAIN_OPEN_SIGNIN") or "0").strip() in ("1", "invited")
    sf = E(V("SECRET_FILE")) or ""
    if not sf or not os.access(sf, os.R_OK): raise SystemExit("refused: %s must name a readable file (the client secret)" % V("SECRET_FILE"))
    hd = names(E(V("HD")))
    if not (hd or opened) or any(not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", x) for x in hd):
        raise SystemExit("refused: %s holds one or more domains (no wildcard, no address)" % V("HD"))
    allow = names(E(V("ALLOW")))
    if not (allow or opened): raise SystemExit("refused: %s is empty (no one could sign in)" % V("ALLOW"))
    for a in allow:
        if a.count("@") != 1 or "*" in a or a.split("@")[1] not in hd:
            raise SystemExit("refused: every %s entry is one exact address in a domain of %s" % (V("ALLOW"), V("HD")))
    return sf, hd, allow


def cfg_people(E, V):
    """-> (secret file, domains, allow-list, operator)"""
    sf, hd, allow = cfg_lists(E, V)
    op = (E(V("OPERATOR")) or "").strip().lower() or None
    if op and op not in allow: raise SystemExit("refused: %s must be on %s" % (V("OPERATOR"), V("ALLOW")))
    return sf, hd, allow, op


STEPUP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "shared", "deploy", "stepup", "persons.json")


def cfg_stepup(E, V):
    """-> the Person ids the operator names as invited to step up, beside the invite list record: the setting V("STEPUP") (comma-separated
    uuids) or, when it is unset, the image's own file shared/deploy/stepup/persons.json. It serves an operator member while nobody can yet
    write signin:invited: only whoever rolls the settings or the image can name one. It names a Person, never an address, and that person
    must still hold the operator's role (step_up.role_holder)"""
    raw = E(V("STEPUP"))
    if raw is None:   # no setting: the image's own file
        try:
            with open(STEPUP_FILE) as f: d = json.load(f)
        except FileNotFoundError: d = {"persons": []}
        except (OSError, ValueError): raise SystemExit("refused: %s is not one JSON object" % STEPUP_FILE) from None
        ps = d.get("persons") if isinstance(d, dict) else None
        if not isinstance(ps, list) or any(not isinstance(x, str) for x in ps): raise SystemExit("refused: %s persons is a list of Person ids" % STEPUP_FILE)
        raw = ",".join(ps)
    out = [x.strip().lower() for x in raw.split(",") if x.strip()]
    for a in out:
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", a):
            raise SystemExit("refused: every %s entry is one Person id (a uuid)" % V("STEPUP"))
    return out


def cfg_door(E, V, name, loop):
    token_url = E(V("TOKEN_URL")) or TOKEN_URL
    if token_url != TOKEN_URL:   # a loopback fake only on a loopback stand that says so (two keys)
        t = urllib.parse.urlsplit(token_url)
        if not (E(V("TEST")) == "1" and loop and t.scheme == "http" and t.hostname in LOOPBACK and "@" not in t.netloc):
            raise SystemExit("refused: %s must be %s's own %s (a loopback fake only with %s=1 and a loopback %s)"
                             % (V("TOKEN_URL"), name, TOKEN_URL, V("TEST"), ORIGIN_ENV))
    if E(V("TEST")) == "1" and not loop: raise SystemExit("refused: %s only with a loopback %s" % (V("TEST"), ORIGIN_ENV))
    return token_url


def cfg_added(E, base):
    """-> {id: settings} of the providers the operator adds (BRAIN_SIGNIN_PROVIDERS, provider.added; unset: none). Each one's settings
    are `base` with its own provider, client and domain rule, no allow-list, and `tag`, which names it and its issuer in every
    seal: through() finds the settings by it, so a provider taken off the list, or given another issuer, admits nobody it admitted before"""
    try: ps = provider.added(E("BRAIN_SIGNIN_PROVIDERS"), PROVIDER)
    except ValueError as e: raise SystemExit("refused: BRAIN_SIGNIN_PROVIDERS: %s" % e) from None
    out = {}
    for i, a in ps.items():
        if not a.domains and not base["open"]:
            raise SystemExit("refused: BRAIN_SIGNIN_PROVIDERS: %s admits nobody: give it domains, or open sign-in (BRAIN_OPEN_SIGNIN)" % i)
        out[i] = dict(base, provider=a.p, tag="%s %s" % (i, a.p.issuers[0]), client_id=a.client_id, secret_file=a.secret_file, token_url=a.p.token_url,
                      allow=[], op=None, domains=a.domains, open=True, invited_only=base["invited_only"] and not a.domains)
    return out


def cfg_keys(E):
    """-> (key, generation, the second generation)"""
    kf = E("BRAIN_SESSION_KEY_FILE")
    if kf:
        with open(kf, "rb") as f: key = f.read()
        if len(key) < 32: raise SystemExit("refused: BRAIN_SESSION_KEY_FILE holds fewer than 32 bytes")
        epoch = (E("BRAIN_SESSION_EPOCH") or "").strip()
        if not epoch: raise SystemExit("refused: BRAIN_SESSION_KEY_FILE needs BRAIN_SESSION_EPOCH (the chart passes the release revision)")
        gen = hashlib.sha256(b"generation\0" + key + b"\0" + epoch.encode()).hexdigest()[:24]
    else: key, gen = secrets.token_bytes(32), secrets.token_urlsafe(18)   # one process: a restart ends every session
    # the MCP connector's tokens (mcp/auth_tokens.py): their own derived key and a generation from the key alone (plus BRAIN_MCP_EPOCH,
    # to end every connector at once), so a release does not sign every connected chat out; with no key file, fresh at each start
    mgen = hashlib.sha256(b"mcp-generation\0" + key + b"\0" + (E("BRAIN_MCP_EPOCH") or "1").strip().encode()).hexdigest()[:24] if kf else gen
    return key, gen, mgen


def cfg_open(E):
    """-> (open sign-in mode, nodes, per-source limit, per-minute limit, writes a day, writes a minute, body cap, budget mode)
    budget mode (BRAIN_OPEN_BUDGET): count (the default) counts every op on the same meters and refuses none for count
    (records/budget.py, COUNT_ONLY); limit (the operator's flag) refuses past the three budgets (nodes, writes a day, writes a minute).
    The body cap holds in both."""
    opn = (E("BRAIN_OPEN_SIGNIN") or "0").strip()
    if opn not in ("0", "1", "invited"):
        raise SystemExit("refused: BRAIN_OPEN_SIGNIN is 0 (off, the default), invited (only the operator's invite list) or 1 (everyone)")
    def num(k, d, lo, hi):
        v = (E(k) or str(d)).strip()
        if not re.fullmatch(r"[0-9]{1,6}", v) or not lo <= int(v) <= hi: raise SystemExit("refused: %s is %d..%d" % (k, lo, hi))
        return int(v)
    nodes, rate_a, rate_m = num("BRAIN_OPEN_NODES", 200, 10, 100000), num("BRAIN_OPEN_RATE_ADDRESS", 5, 1, 60), \
        num("BRAIN_OPEN_RATE_MINUTE", 30, 1, 10000)
    wday, wmin, bcap = num("BRAIN_OPEN_WRITES_DAY", 5000, 10, 1000000), num("BRAIN_OPEN_WRITES_MINUTE", 120, 1, 10000), \
        num("BRAIN_OPEN_BODY_CAP", 262144, 4096, 8388608)
    bmode = (E("BRAIN_OPEN_BUDGET") or "count").strip()
    if bmode not in ("limit", "count"):
        raise SystemExit("refused: BRAIN_OPEN_BUDGET is count (counted, never limited; the default) or limit (refused past the budgets)")
    return opn, nodes, rate_a, rate_m, wday, wmin, bcap, bmode

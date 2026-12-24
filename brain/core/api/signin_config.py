"""signin_config.py · the pieces signin.configure() reads from the environment, one refusal each. Every signin global is read as signin.NAME at call time, because the offline checks reassign them."""
import json, hashlib, os, re, secrets, urllib.parse
import provider
import signin


def cfg_origin(E, name):
    """-> (origin, is loopback)"""
    origin = (E(signin.ORIGIN_ENV) or "").rstrip("/")
    u = urllib.parse.urlsplit(origin)
    if not origin or u.scheme not in ("https", "http") or not u.hostname or u.path or u.query or u.fragment or "@" in u.netloc:
        raise SystemExit("refused: %s sign-in needs %s, this site's own origin (scheme://host[:port], nothing after it)" % (name, signin.ORIGIN_ENV))
    loop = u.hostname in signin.LOOPBACK
    if u.scheme != "https" and not loop: raise SystemExit("refused: %s must be https outside loopback (its cookie is a session)" % signin.ORIGIN_ENV)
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


STEPUP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared", "deploy", "stepup", "persons.json")


def cfg_stepup(E, V):
    """step 72.4b: -> the Person ids the operator names in its own settings as invited to step up (V("STEPUP"), comma-separated
    uuids), beside the invite list record. The bootstrap for an operator member when nobody can yet write signin:invited: a settings
    line, so only whoever rolls the settings can name one; a Person, never an address (no address string can stand in for it), and
    it still must hold the operator's role (role_holder)"""
    raw = E(V("STEPUP"))
    if raw is None:                                                    # no setting: the image's own sealed file, shared/deploy/stepup/persons.json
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
    token_url = E(V("TOKEN_URL")) or signin.TOKEN_URL
    if token_url != signin.TOKEN_URL:   # a loopback fake only on a loopback stand that says so (two keys)
        t = urllib.parse.urlsplit(token_url)
        if not (E(V("TEST")) == "1" and loop and t.scheme == "http" and t.hostname in signin.LOOPBACK and "@" not in t.netloc):
            raise SystemExit("refused: %s must be %s's own %s (a loopback fake only with %s=1 and a loopback %s)"
                             % (V("TOKEN_URL"), name, signin.TOKEN_URL, V("TEST"), signin.ORIGIN_ENV))
    if E(V("TEST")) == "1" and not loop: raise SystemExit("refused: %s only with a loopback %s" % (V("TEST"), signin.ORIGIN_ENV))
    return token_url


def cfg_added(E, base):
    """-> {id: settings} of the providers the operator adds (BRAIN_SIGNIN_PROVIDERS, provider.added; unset: none). Each one's settings
    are `base` with its own provider, client and domain rule, no allow-list, and `tag`, which names it and its issuer in every
    seal: signin.through finds the settings by it, so a provider taken off the list, or given another issuer, admits nobody it did before"""
    try: ps = provider.added(E("BRAIN_SIGNIN_PROVIDERS"), signin.PROVIDER)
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
    # the MCP connector's tokens (mcpauth.py): their own derived key and a generation from the key alone (plus BRAIN_MCP_EPOCH, to end
    # every connector at once), so a release does not sign every connected chat out; with no key file, fresh at each start like a session
    mgen = hashlib.sha256(b"mcp-generation\0" + key + b"\0" + (E("BRAIN_MCP_EPOCH") or "1").strip().encode()).hexdigest()[:24] if kf else gen
    return key, gen, mgen


def cfg_open(E):
    """-> (open sign-in mode, nodes, per-source limit, per-minute limit, writes a day, writes a minute, body cap, budget mode)
    budget mode (BRAIN_OPEN_BUDGET): count (the default) counts every op on the same meters
    and refuses none for count (server.COUNT_ONLY); limit (the operator's flag) refuses past the three budgets (nodes, writes a day,
    writes a minute). The body cap holds in both."""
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

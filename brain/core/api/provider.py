"""provider.py · the one sign-in provider, as data (an OpenID Connect issuer, declared outside the core: shared/deploy/signin/<id>.json).

The core keeps the generic primitive (signin.py: state, PKCE S256, nonce, the code exchange at the pinned token door, the claim
checks, admission, sessions); which issuer it talks to, under which environment names, is read from one declaration:

  {"id": "<a-z0-9->", "name": "<shown to people>", "type": "oauth",
   "auth_url": "https://...", "token_url": "https://...", "jwks_uri": "https://...", "issuers": ["https://...", ...],
   "scope": "openid ...", "env": "BRAIN_<X>_", "domain_claim": "<claim>", "domain_hint": "<auth parameter>", "picture_host": "<domain>"}

load(path) -> P, frozen. Refused (ValueError, said plainly): a file that is not one JSON object with exactly these fields; an auth or token
URL that is not https (no userinfo, no fragment, a host); no issuers; a bad id; more than one provider (a directory with more than
one declaration, or a list): open_id is not scoped by its issuer, so two providers could map two people to one id.
The token door is trusted as the source of the id token (OIDC Core 3.1.3.7: straight from it over TLS, no proxy, no redirect);
jwks_uri is declared, not used."""
import json, os, re, typing, urllib.parse

FIELDS = ("id", "name", "type", "auth_url", "token_url", "jwks_uri", "issuers", "scope", "env", "domain_claim", "domain_hint", "picture_host")
ID = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
ENV = re.compile(r"BRAIN_[A-Z][A-Z0-9]{0,31}_\Z")
DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+\Z")
WORD = re.compile(r"[a-z_]{1,32}\Z")
VARS = ("CLIENT_ID", "SECRET_FILE", "ALLOW", "HD", "OPERATOR", "TOKEN_URL", "TEST", "STEPUP")   # the only names a declaration's env prefix opens
DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared", "deploy", "signin")


class P(typing.NamedTuple):
    id: str
    name: str
    type: str
    auth_url: str
    token_url: str
    jwks_uri: str
    issuers: tuple
    scope: str
    env: str
    domain_claim: str
    domain_hint: str
    picture_host: str

    def var(self, k):
        """the environment name of setting k (one of VARS): the declaration's prefix and k"""
        if k not in VARS: raise KeyError(k)
        return self.env + k


def https(v, what):
    u = urllib.parse.urlsplit(v) if isinstance(v, str) else None
    if not u or u.scheme != "https" or not u.hostname or "@" in u.netloc or u.fragment or any(c.isspace() for c in v):
        raise ValueError("%s must be an https address (a host, no userinfo, no fragment)" % what)
    return v


def _check_names(d):
    if not isinstance(d["id"], str) or not ID.match(d["id"]): raise ValueError("id is 1-32 of a-z 0-9 -, starting with a letter")
    for k in ("name", "scope"):
        if not isinstance(d[k], str) or not 0 < len(d[k]) <= 200 or any(ord(c) < 32 for c in d[k]): raise ValueError("%s is 1-200 plain characters" % k)
    if d["type"] != "oauth": raise ValueError("type is oauth")
    if "openid" not in d["scope"].split(): raise ValueError("scope includes openid")


def _check_claims(d):
    if not isinstance(d["env"], str) or not ENV.match(d["env"]): raise ValueError("env is a prefix BRAIN_<X>_")
    for k in ("domain_claim", "domain_hint"):
        if not isinstance(d[k], str) or not WORD.match(d[k]): raise ValueError("%s is a claim or parameter name" % k)
    if not isinstance(d["picture_host"], str) or not DOMAIN.match(d["picture_host"]): raise ValueError("picture_host is a domain")


def check(d):
    """one declaration (a dict) -> P, or ValueError"""
    if not isinstance(d, dict): raise ValueError("a declaration is one JSON object")
    if set(d) != set(FIELDS): raise ValueError("a declaration has exactly the fields %s" % ", ".join(FIELDS))
    _check_names(d)
    for k in ("auth_url", "token_url", "jwks_uri"): https(d[k], k)
    iss = d["issuers"]
    if not isinstance(iss, list) or not iss or not all(isinstance(x, str) and x and not any(c.isspace() for c in x) for x in iss):
        raise ValueError("issuers is a list of one or more issuers")
    _check_claims(d)
    return P(**dict(d, issuers=tuple(iss)))


def load(path=None):
    """the one provider declared at path (a file, or a directory of <id>.json files; default shared/deploy/signin) -> P. ValueError when
    it is not exactly one well-formed declaration, or a file's name is not its id"""
    path = path or DEFAULT
    files = sorted(os.path.join(path, f) for f in os.listdir(path) if f.endswith(".json")) if os.path.isdir(path) else [path]
    if not files: raise ValueError("no sign-in provider is declared in %s" % path)
    if len(files) > 1: raise ValueError("more than one sign-in provider is declared in %s (one only: open_id is not scoped by issuer)" % path)
    with open(files[0], encoding="utf-8") as f: d = json.load(f)
    if isinstance(d, list):
        if len(d) != 1: raise ValueError("more than one sign-in provider is declared in %s (one only: open_id is not scoped by issuer)" % files[0])
        d = d[0]
    p = check(d)
    if os.path.basename(files[0]) != p.id + ".json" and os.path.isdir(path): raise ValueError("%s declares id %s: its file is %s.json" % (files[0], p.id, p.id))
    return p

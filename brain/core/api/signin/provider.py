"""The sign-in providers, as data (OpenID Connect issuers).

Two sources: the declared provider (outside the core: shared/deploy/signin/<id>.json; load), and the ones the operator adds in its
settings (added).

The core keeps the generic primitive (round_trip.py and session.py: state, PKCE S256, nonce, the code exchange at the pinned token door,
the claim checks, admission, sessions); which issuer it talks to, under which environment names, is read from one declaration:

  {"id": "<a-z0-9->", "name": "<shown to people>", "type": "oauth",
   "auth_url": "https://...", "token_url": "https://...", "jwks_uri": "https://...", "issuers": ["https://...", ...],
   "scope": "openid ...", "env": "BRAIN_<X>_", "domain_claim": "<claim>", "domain_hint": "<auth parameter>", "picture_host": "<domain>"}

load(path) -> P, frozen. Refused (ValueError, said plainly): a file that is not one JSON object with exactly these fields; an auth or token
URL that is not https (no userinfo, no fragment, a host); no issuers; a bad id; more than one provider (a directory with more than
one declaration, or a list): the declared provider's ids are not scoped by issuer, so two could map two people to one id.
The token door is trusted as the source of the id token (OIDC Core 3.1.3.7: straight from it over TLS, no proxy, no redirect);
jwks_uri is declared, not used.

added(text, declared, readable) -> {id: Added}: the providers the operator adds beside the declared one, a JSON list in the settings
(BRAIN_SIGNIN_PROVIDERS; unset or empty: none). Each entry has its own client and exactly one issuer, which no other provider here
shares: a person who signs in through it is a person of that issuer and its subject (admit.open_id), never of an address. An entry:

  {"id": "<a-z0-9->", "name": "<shown to people>", "issuer": "https://...", "auth_url": "https://...", "token_url": "https://...",
   "client_id": "...", "secret_file": "/path/of/the/client/secret",
   "scope": "openid email profile", "domains": ["example.com"], "domain_claim": "<claim>"}      (the last line: may be left out)

domains: only a verified address in one of them is admitted, and it is admitted whatever the open sign-in mode; left out, the open
sign-in mode alone decides. domain_claim: the id token must also name that domain in this claim."""

import json
import os
import re
import typing
import urllib.parse

FIELDS = ("id", "name", "type", "auth_url", "token_url", "jwks_uri", "issuers", "scope", "env", "domain_claim", "domain_hint", "picture_host")
ID = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
ENV = re.compile(r"BRAIN_[A-Z][A-Z0-9]{0,31}_\Z")
DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+\Z")
WORD = re.compile(r"[a-z_]{1,32}\Z")
VARS = ("CLIENT_ID", "SECRET_FILE", "ALLOW", "HD", "OPERATOR", "TOKEN_URL", "TEST", "STEPUP")   # the only names a declaration's env prefix opens
DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "shared", "deploy", "signin")


ENTRY = ("id", "name", "issuer", "auth_url", "token_url", "client_id", "secret_file")   # what an added provider's entry must say
ENTRY_MAY = {"scope": "openid email profile", "domains": [], "domain_claim": ""}        # and what it may
RESERVED = ("own",)   # /api/auth/callback/own is another door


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


class Added(typing.NamedTuple):
    """a provider the operator added: its declaration, its client, and its domain rule"""
    p: P
    client_id: str
    secret_file: str
    domains: tuple


def bare(iss):
    """an issuer as it is compared with another: no scheme, no closing slash, lower-case"""
    return iss.split("://")[-1].rstrip("/").lower()


def _check_domains(d):
    if not isinstance(d["domains"], list) or any(not isinstance(x, str) or not DOMAIN.fullmatch(x) for x in d["domains"]):
        raise ValueError("domains is a list of domains, lower-case (no wildcard, no address)")
    if d["domain_claim"] != "" and (not isinstance(d["domain_claim"], str) or not WORD.fullmatch(d["domain_claim"])): raise ValueError("domain_claim is a claim name")
    if d["domain_claim"] and not d["domains"]: raise ValueError("domain_claim needs domains")


def _entry(d, readable):
    """one entry of the operator's list -> Added, or ValueError"""
    if not isinstance(d, dict): raise ValueError("a provider is one JSON object")
    if not set(ENTRY) <= set(d) <= set(ENTRY) | set(ENTRY_MAY):
        raise ValueError("a provider has the fields %s and may have %s" % (", ".join(ENTRY), ", ".join(ENTRY_MAY)))
    d = dict(ENTRY_MAY, **d)
    _check_names(dict(d, type="oauth"))
    if any(c in d["name"] for c in "<>&\"'"): raise ValueError("name holds no < > & or quote")
    for k in ("issuer", "auth_url", "token_url"):
        if "?" in https(d[k], k) or len(d[k]) > 512: raise ValueError("%s has no query and at most 512 characters" % k)
    if not isinstance(d["client_id"], str) or not re.fullmatch(r"[!-~]{1,512}", d["client_id"]): raise ValueError("client_id is 1-512 plain characters")
    if not isinstance(d["secret_file"], str) or not d["secret_file"] or not readable(d["secret_file"]): raise ValueError("secret_file must name a readable file")
    _check_domains(d)
    p = P(id=d["id"], name=d["name"], type="oauth", auth_url=d["auth_url"], token_url=d["token_url"], jwks_uri="", issuers=(d["issuer"],),
          scope=d["scope"], env="", domain_claim=d["domain_claim"], domain_hint="", picture_host="")
    return Added(p, d["client_id"], d["secret_file"], tuple(d["domains"]))


def added(text, declared, readable=lambda f: os.access(f, os.R_OK)):
    """the operator's list (JSON text) beside the provider `declared` -> {id: Added}; ValueError, said plainly, for anything unsafe:
    an id or an issuer used twice (the declared provider's included) would let two providers answer for one person"""
    if not (text or "").strip(): return {}
    try: ds = json.loads(text)
    except ValueError: raise ValueError("it is not JSON") from None
    if not isinstance(ds, list): raise ValueError("it is a JSON list of providers")
    out: dict = {}
    ids, issuers = {declared.id, *RESERVED}, {bare(x) for x in declared.issuers}
    for n, d in enumerate(ds, 1):
        try: a = _entry(d, readable)
        except ValueError as e: raise ValueError("provider %d: %s" % (n, e)) from None
        iss = bare(a.p.issuers[0])
        if a.p.id in ids: raise ValueError("provider %d: the id %s is taken" % (n, a.p.id))
        if iss in issuers: raise ValueError("provider %d: its issuer is another provider's" % n)
        ids.add(a.p.id); issuers.add(iss); out[a.p.id] = a
    return out

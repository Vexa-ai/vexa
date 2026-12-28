"""The sign-in of an agent's client: discovery, the consent page and the way back.

The MCP authorization flow (MCP spec 2025-06-18 / 2025-11-25: OAuth 2.1 with
PKCE S256, RFC 9728 protected-resource metadata, RFC 8414 / OIDC discovery, RFC 7591 dynamic client registration), backed by the core's
own Google sign-in (signin/: the same Google client, the same callback, the same admission). No second Google app, no second key.

What it serves, all under /api/oauth/ and on /mcp:
  * GET  /api/oauth/protected-resource                       RFC 9728 metadata for the resource <origin>/mcp; /mcp's 401 names it
  * GET  /api/oauth/.well-known/oauth-authorization-server    the authorization server's metadata (issuer <origin>/api/oauth);
    GET  /api/oauth/.well-known/openid-configuration          the same document (the discovery path a client tries for a path issuer)
  * POST /api/oauth/register    RFC 7591: a public client (no secret); its client_id is a seal of its redirect URIs, nothing is stored
  * GET  /api/oauth/authorize   PKCE S256 required; the person signs in with Google (account chooser), state prefix vxm_ on the shared
                                callback /api/auth/callback/google; the code (120 s, one use on any replica: used_once.py) goes to the client's redirect
  * POST /api/oauth/token       authorization_code (PKCE checked) and refresh_token grants; a 1 h access token, a 30-day refresh token
  * POST /api/oauth/revoke      RFC 7009: ends the token's grant (access and refresh) on every replica; 200, or 503 when it could not be
                                recorded (revoke)
  * GET /.well-known/oauth-protected-resource[/mcp], /.well-known/oauth-authorization-server[/api/oauth] and
    /.well-known/openid-configuration/api/oauth: the same documents at the root paths a client probes without a 401 (the edge must forward them)
  * a client_id may also be a Client ID Metadata Document URL (claude.ai's connector and Claude Code name themselves this way):
    fetched under fixed rules (https:443, public addresses only, pinned, 5 s, 10 KB, no redirects), cached max-age
  * POST /mcp with Authorization: Bearer vxa.<seal>: the token's person is the caller, with the agent claim "connector" (the same
    refusals as a browser session: no vouch, no limits, releases or caps, nothing landed on "all"). The token is read on /mcp and on the
    /v1 doors whose auth is "connector", nowhere else.
Who may connect: exactly who may sign in to the panel with the declared provider (auth_tokens.person_ok), re-checked on every call and
every refresh, so taking an address off BRAIN_GOOGLE_ALLOW cuts its connector at once. Which clients: redirect URIs on BRAIN_MCP_REDIRECTS
(default Claude's two callbacks and ChatGPT's one) or a loopback http redirect (RFC 8252, a native client such as Claude Code). Tokens:
HMAC seals with a key derived from the sign-in key (signin/config.py, k_mcp); ending every connector at once = a new BRAIN_MCP_EPOCH or a
new key. Nothing here logs a code, state, token, cookie, secret or address; a refusal is logged by its fixed word (admit.say_refused).
"""

import hashlib
import hmac
import html
import json
import re
import secrets
import time
import urllib.parse

from core.api.oauth import clients as auth_clients
from core.api.oauth import tokens as auth_tokens
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import ended
from core.api.signin import new_account
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session

STATE_COOKIE = ("__Host-brain-mcp", "brain-mcp")      # (https, loopback): its own Lax cookie, so a panel sign-in at the same time is untouched


def configure(signin_cfg, env=None):
    """-> the settings, or None when Google sign-in is off. Unsafe redirect settings refuse the start."""
    import os
    if not signin_cfg or signin_cfg.get("link"): return None   # its sign-in is a provider's round trip; a brain signing in by link has none
    E = (env if env is not None else os.environ).get
    if (E("BRAIN_MCP_OAUTH") or "1").strip() == "0": return None
    red = [x.strip() for x in (E("BRAIN_MCP_REDIRECTS") or ",".join(auth_clients.REDIRECTS)).split(",") if x.strip()]
    for r in red:
        u = urllib.parse.urlsplit(r)
        if u.scheme != "https" or not u.hostname or u.query or u.fragment or "@" in u.netloc or "*" in r:
            raise SystemExit("refused: every BRAIN_MCP_REDIRECTS entry is one exact https URL (no query, fragment, userinfo or wildcard)")
    o = signin_cfg["origin"]
    return {"origin": o, "issuer": o + auth_tokens.PREFIX, "resource": o + "/mcp", "redirects": red, "k": signin_cfg["k_mcp"], "g": signin_cfg["mgen"],
            "cookie": STATE_COOKIE[0] if signin_cfg["secure"] else STATE_COOKIE[1], "secure": signin_cfg["secure"]}


def challenge(cfg, error=None):
    """the WWW-Authenticate header on /mcp's 401 (RFC 9728 § 5.1; RFC 6750 § 3)"""
    v = 'Bearer resource_metadata="%s%s/protected-resource", scope="%s"' % (cfg["origin"], auth_tokens.PREFIX, auth_tokens.SCOPE)
    return ("WWW-Authenticate", v + (', error="%s"' % error if error else ""))


# ---- the doors ------------------------------------------------------------------------------------------------------------------
JSON_HDR = [("Access-Control-Allow-Origin", "*"), ("Pragma", "no-cache")]


def answer(h, m, p, q):
    """every path under /api/oauth/"""
    cfg = auth_tokens.CFG
    bad = session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": "invalid_request", "error_description": bad[1]}, headers=[("Connection", "close")])
    sub = p[len(auth_tokens.PREFIX):]
    gets = {"/protected-resource": prm, "/.well-known/oauth-protected-resource": prm, "/.well-known/oauth-authorization-server": asm,
            "/.well-known/openid-configuration": asm, "/jwks": jwks, "/authorize": authorize}
    posts = {"/register": register, "/token": token, "/revoke": revoke}
    f = gets.get(sub) if m == "GET" else posts.get(sub) if m == "POST" else None
    if not f:
        if sub in gets or sub in posts: return h.send(405, {"error": "invalid_request", "error_description": "method not allowed"},
                                                     headers=[("Allow", "GET" if sub in gets else "POST")])
        return h.send(404, {"error": "no such path"})
    return f(cfg, h, q)


WELL_KNOWN = ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
              "/.well-known/oauth-authorization-server/api/oauth", "/.well-known/openid-configuration/api/oauth")


def well_known(h, m, p, q):
    """the RFC 9728 / RFC 8414 root paths a client probes when it has not seen /mcp's 401 (Claude Code's `mcp login`
    does: /.well-known/oauth-protected-resource[/mcp], then the server's metadata). The same documents as under /api/oauth/."""
    bad = session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": "invalid_request", "error_description": bad[1]}, headers=[("Connection", "close")])
    return (prm if "protected-resource" in p else asm)(auth_tokens.CFG, h, q)


def prm(cfg, h, q):
    return h.send(200, {"resource": cfg["resource"], "authorization_servers": [cfg["issuer"]], "bearer_methods_supported": ["header"],
                        "scopes_supported": [auth_tokens.SCOPE], "resource_name": urllib.parse.urlsplit(cfg["resource"]).hostname or "brain"}, headers=JSON_HDR)


def asm(cfg, h, q):
    i = cfg["issuer"]
    return h.send(200, {"issuer": i, "authorization_endpoint": i + "/authorize", "token_endpoint": i + "/token", "registration_endpoint": i + "/register",
                        "jwks_uri": i + "/jwks", "scopes_supported": [auth_tokens.SCOPE], "response_types_supported": ["code"], "response_modes_supported": ["query"],
                        "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"],
                        "token_endpoint_auth_methods_supported": ["none"], "authorization_response_iss_parameter_supported": True,
                        "client_id_metadata_document_supported": True, "revocation_endpoint": i + "/revoke",
                        "revocation_endpoint_auth_methods_supported": ["none"],
                        # OIDC discovery readers require these three; no id token is ever issued here (no openid scope)
                        "subject_types_supported": ["public"], "id_token_signing_alg_values_supported": ["none"]}, headers=JSON_HDR)


def jwks(cfg, h, q): return h.send(200, {"keys": []}, headers=JSON_HDR)


def body_of(h):
    """a POST body: form-encoded (RFC 6749) or JSON (RFC 7591), at most 16 KB -> dict, or None"""
    n = int(h.headers.get("Content-Length") or 0)
    if n > 16384: return None
    raw = h.rfile.read(n) if n else b""
    ct = (h.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    try:
        if ct == "application/json": d = json.loads(raw or b"{}")
        else:
            d = {}
            for k, v in urllib.parse.parse_qsl(raw.decode(), keep_blank_values=True, strict_parsing=bool(raw)):
                if k in d: return None                                   # a repeated parameter is refused (RFC 6749 § 3.1)
                d[k] = v
    except (ValueError, UnicodeDecodeError): return None
    return d if isinstance(d, dict) else None


def oerr(h, status, code, why):
    admit.say_refused(code)
    return h.send(status, {"error": code, "error_description": why}, headers=JSON_HDR)


def register(cfg, h, q):
    """RFC 7591: redirect_uris (each allowed), a public client; nothing is stored, the client_id carries the registration"""
    d = body_of(h)
    if d is None: return oerr(h, 400, "invalid_client_metadata", "the body is a JSON object")
    r = d.get("redirect_uris")
    if not isinstance(r, list) or not 1 <= len(r) <= 5 or not all(isinstance(x, str) for x in r):
        return oerr(h, 400, "invalid_redirect_uri", "redirect_uris: one to five URLs")
    if not all(auth_clients.redirect_ok(cfg, x) for x in r): return oerr(h, 400, "invalid_redirect_uri", "a redirect URI this brain does not serve")
    am = d.get("token_endpoint_auth_method", "none")
    if am != "none": return oerr(h, 400, "invalid_client_metadata", "token_endpoint_auth_method: none (a public client, PKCE)")
    gt = d.get("grant_types", ["authorization_code", "refresh_token"])
    if not isinstance(gt, list) or not all(isinstance(x, str) for x in gt) or not set(gt) <= {"authorization_code", "refresh_token"}:
        return oerr(h, 400, "invalid_client_metadata", "grant_types")
    name = "".join(c for c in str(d.get("client_name") or "")[:80] if c.isprintable())
    now = int(time.time())
    cid = auth_tokens.seal(cfg, "c", {"r": r, "n": name, "i": now, "s": secrets.token_urlsafe(9)})   # each registration its own id
    return h.send(201, {"client_id": cid, "client_id_issued_at": now, "redirect_uris": r, "client_name": name, "token_endpoint_auth_method": "none",
                        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": auth_tokens.SCOPE}, headers=JSON_HDR)


def page(h, status, *text, title="We could not connect", links=(), more=()):
    """a page of ours: a title, a paragraph for each text, and links [(address, words)]. Everything is escaped here, a link's address
    whole, after it was put together: a local client's return address may hold quotes and tags"""
    body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><meta name=color-scheme content='light dark'>"
            "<title>Connect</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto;padding:0 1rem;overflow-wrap:anywhere'>"
            "<h1>%s</h1>%s%s</body>" % (html.escape(title), "".join("<p>%s</p>" % html.escape(x) for x in text),
                                        "".join('<p><a href="%s">%s</a></p>' % (html.escape(to), html.escape(x)) for to, x in links)))
    return h.send(status, raw=body.encode(), ctype="text/html; charset=utf-8", headers=session.OWN + list(more))


def back(redirect, params):
    return redirect + ("&" if "?" in redirect else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})


def authorize(cfg, h, q):
    f = round_trip.first
    cl = auth_clients.client_of(cfg, f(q, "client_id"))
    if not cl: admit.say_refused(auth_clients.why_none(f(q, "client_id"))); return page(h, 400, "This connector is not registered here.")
    red = f(q, "redirect_uri") or (cl["r"][0] if len(cl["r"]) == 1 else None)
    if not auth_clients.registered(red, cl["r"]):
        admit.say_refused("return_address"); return page(h, 400, "The connector's return address does not match its registration.")
    st = f(q, "state")
    def no(code, why):
        admit.say_refused(code)
        return h.send(302, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", back(red, {"error": code,
                      "error_description": why, "state": st, "iss": cfg["issuer"]}))])
    if f(q, "response_type") != "code": return no("unsupported_response_type", "response_type=code")
    cc = f(q, "code_challenge")
    if f(q, "code_challenge_method") != "S256" or not isinstance(cc, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", cc):
        return no("invalid_request", "PKCE S256 is required")
    res = f(q, "resource")
    if res is not None and res.rstrip("/") != cfg["resource"]: return no("invalid_target", "the resource is %s" % cfg["resource"])
    if st is not None and len(st) > 512: return no("invalid_request", "state is at most 512 characters")
    sc = config.CFG
    gstate, verifier, nonce = auth_tokens.STATE_PREFIX + secrets.token_urlsafe(24), secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    to = config.AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": sc["client_id"], "redirect_uri": sc["origin"] + "/api/auth/callback/google", "response_type": "code",
        "scope": "openid email profile", "state": gstate, "nonce": nonce, "prompt": "select_account",
        "code_challenge": sealed_values.b64e(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
        | ({"hd": sc["hd"][0]} if len(sc["hd"]) == 1 and not sc.get("open") else {}))   # open sign-in: any Google account may choose (as round_trip.auth_request)
    ck = auth_tokens.seal(cfg, "s", {"s": gstate, "v": verifier, "n": nonce, "c": f(q, "client_id"), "r": red, "cc": cc, "cs": st,
                         "x": int(time.time()) + session.STATE_SECONDS})
    return h.send(302, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", to), cookie(cfg, ck, session.STATE_SECONDS)])


def cookie(cfg, v, age):
    return ("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax%s" % (cfg["cookie"], v, age, "; Secure" if cfg["secure"] else ""))


def is_mine(q):
    """the shared Google callback carries a connector's state (vxm_): this module answers it"""
    v = q.get("state") or []
    return bool(auth_tokens.CFG) and len(v) == 1 and v[0].startswith(auth_tokens.STATE_PREFIX)


def callback(h, q):
    """GET /api/auth/callback/google with a vxm_ state: the person is who Google says, admitted like the panel's sign-in; a code goes
    to the client's own redirect. A person who is not admitted reads why on a page of ours (not_admitted)"""
    cfg, f = auth_tokens.CFG, round_trip.first
    bad = session.strict(h)
    if bad: h.close_connection = True; return h.send(bad[0], {"error": bad[1]}, headers=session.OWN + [("Connection", "close")])
    st = auth_tokens.unseal(cfg, "s", session.cookies(h).get(cfg["cookie"]) or "")
    gstate, code = f(q, "state"), f(q, "code")
    if not st or not isinstance(st.get("s"), str) or not gstate or not hmac.compare_digest(st["s"], gstate): return start_again(h, "too_late")
    if not auth_tokens.used_once(st["s"], st["x"]): return start_again(h, "used_before")
    red = st.get("r")
    cl = auth_clients.client_of(cfg, st.get("c"))
    if not cl: return start_again(h, auth_clients.why_none(st.get("c")))
    if not auth_clients.registered(red, cl["r"]): return start_again(h, "return_address")
    if f(q, "error") or not code:
        admit.say_refused("cancelled")
        return done(cfg, h, back(red, {"error": "access_denied", "state": st.get("cs"), "iss": cfg["issuer"]}))
    person, addr, hd, k, mode, sub = new_account.provider_person(config.CFG, code, st.get("v") or "", st.get("n") or "")
    if not person: return not_admitted(cfg, h, st, addr or "sign-in refused", hd)
    c = auth_tokens.seal(cfg, "code", dict({"p": person, "e": addr, "hd": hd, "k": k, "c": st["c"], "r": red, "cc": st["cc"], "a": int(time.time()),
                                "x": int(time.time()) + auth_tokens.CODE_SECONDS, "s": secrets.token_urlsafe(16)}, **who(mode, sub)))
    return done(cfg, h, back(red, {"code": c, "state": st.get("cs"), "iss": cfg["issuer"]}))


def start_again(h, word):
    admit.say_refused(word)
    return page(h, 403, "The sign-in was not completed. Please start again from your connector.")


def not_admitted(cfg, h, st, why, addr):
    """the answer for a person the sign-in refused. addr: the address the provider has just proved, given only when it is not admitted. That
    person reads a page of ours, the same whatever the reason and showing no address but this one, and chooses: another account (the
    client's own request again) or back to the client, with the answer it always got. A list that cannot be read is a page too: busy, try
    again. Any other refusal goes straight back to the client"""
    def to_client(code): return back(st["r"], {"error": code, "error_description": why, "state": st.get("cs"), "iss": cfg["issuer"]})
    again = back(cfg["issuer"] + "/authorize", {"response_type": "code", "client_id": st["c"], "redirect_uri": st["r"], "code_challenge": st["cc"],
                                                "code_challenge_method": "S256", "state": st.get("cs")})
    drop = [cookie(cfg, "", 0)]
    if why == admit.BUSY:
        return page(h, 503, why, title="Busy, try again", more=drop,
                    links=[(again, "Try again"), (to_client("temporarily_unavailable"), "Go back to your assistant")])
    if not addr: return done(cfg, h, to_client("access_denied"))
    return page(h, 403, "You chose %s at %s. This Brain is not open to that account." % (addr, config.doors(config.CFG).name),
                "If you have another account, you can choose it instead.", title="This account cannot open this Brain", more=drop,
                links=[(again, "Choose another account"), (to_client("access_denied"), "Go back to your assistant")])


def done(cfg, h, to):
    """the callback's answer: back to the connector at `to`, dropping the connector's state cookie"""
    return h.send(302, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", to), cookie(cfg, "", 0)])


def who(mode, sub):
    """an open person's mode and Google subject, carried in its code and tokens (person_ok re-checks the invite list by it); nothing for the allow-list"""
    return {"m": "c", "u": sub} if mode == "c" else {}


def tokens(cfg, p, e, hd, c, a, gi, k=None, w=None):
    """gi: the grant id, minted at the code exchange and carried by every refresh; /revoke ends the grant (both tokens). w: who()"""
    now, w = int(time.time()), w or {}
    at = "vxa." + auth_tokens.seal(cfg, "at", dict({"p": p, "e": e, "hd": hd, "k": k, "c": c, "aud": cfg["resource"], "gi": gi, "x": now + auth_tokens.ACCESS_SECONDS, "s": secrets.token_urlsafe(12)}, **w))
    rt = "vxr." + auth_tokens.seal(cfg, "rt", dict({"p": p, "e": e, "hd": hd, "k": k, "c": c, "a": a, "gi": gi, "x": min(now + auth_tokens.REFRESH_SECONDS, a + auth_tokens.MAX_SECONDS), "s": secrets.token_urlsafe(12)}, **w))
    return {"access_token": at, "token_type": "Bearer", "expires_in": auth_tokens.ACCESS_SECONDS, "refresh_token": rt, "scope": auth_tokens.SCOPE}


def _grant_code(cfg, h, d, cid):
    c = auth_tokens.unseal(cfg, "code", d.get("code") or "")
    if not c or c.get("c") != cid or d.get("redirect_uri", c["r"]) != c["r"]: return oerr(h, 400, "invalid_grant", "the code is not valid")
    if not auth_tokens.pkce_ok(d.get("code_verifier"), c.get("cc")): return oerr(h, 400, "invalid_grant", "the code verifier does not match")
    if not auth_tokens.used_once("code:" + c["s"], c["x"]): return oerr(h, 400, "invalid_grant", "the code was used")
    if not auth_tokens.person_ok(cfg, c): return oerr(h, 400, "invalid_grant", "this account is not admitted")
    return h.send(200, tokens(cfg, c["p"], c["e"], c["hd"], cid, c["a"], secrets.token_urlsafe(12), c.get("k"), who(c.get("m"), c.get("u"))), headers=JSON_HDR)


def _grant_refresh(cfg, h, d, cid):
    rt = d.get("refresh_token") or ""
    r = auth_tokens.unseal(cfg, "rt", rt[4:]) if rt.startswith("vxr.") else None
    if not r or r.get("c") != cid or not isinstance(r.get("a"), int) or not isinstance(r.get("gi"), str) or auth_tokens.revoked(r["gi"]):
        return oerr(h, 400, "invalid_grant", "the refresh token is not valid")
    if not auth_tokens.person_ok(cfg, r): return oerr(h, 400, "invalid_grant", "this account is not admitted")
    fresh = auth_tokens.used_once("refresh:" + str(r.get("s")), r["x"])   # a refresh token works once: each refresh gives the next one
    if fresh is None: return oerr(h, 503, "temporarily_unavailable", "try again")
    if not fresh:                                                        # used again: a copy is abroad, so the whole grant ends
        ended.end(r["gi"], int(time.time()) + auth_tokens.MAX_SECONDS)
        return oerr(h, 400, "invalid_grant", "the refresh token was used before: sign in again")
    return h.send(200, tokens(cfg, r["p"], r["e"], r["hd"], cid, r["a"], r["gi"], r.get("k"), who(r.get("m"), r.get("u"))), headers=JSON_HDR)


TOKEN_PARAMS = ("client_secret", "client_id", "resource", "grant_type", "code", "redirect_uri", "code_verifier", "refresh_token")   # what token reads; a null is not judged here


def token(cfg, h, q):
    d = body_of(h)
    if d is None: return oerr(h, 400, "invalid_request", "a form-encoded body, each parameter once")
    if any(d.get(k) is not None and not isinstance(d[k], str) for k in TOKEN_PARAMS): return oerr(h, 400, "invalid_request", "each parameter is text")
    if d.get("client_secret"): return oerr(h, 401, "invalid_client", "a public client sends no secret")
    cid = d.get("client_id")
    if not auth_clients.client_of(cfg, cid): return oerr(h, 401, "invalid_client", "this client is not registered here")
    res = d.get("resource")
    if res is not None and res.rstrip("/") != cfg["resource"]: return oerr(h, 400, "invalid_target", "the resource is %s" % cfg["resource"])
    g = d.get("grant_type")
    if g == "authorization_code": return _grant_code(cfg, h, d, cid)
    if g == "refresh_token": return _grant_refresh(cfg, h, d, cid)
    return oerr(h, 400, "unsupported_grant_type", "authorization_code or refresh_token")


def revoke(cfg, h, q):
    """RFC 7009: an access or refresh token -> its grant ends (both tokens), here at once and on every replica within
    ended.FRESH s (ended.py, as a sign-out). 200 whatever the token; 503 when the fact could not be
    written (RFC 7009 2.2.1: the client retries)."""
    d = body_of(h) or {}
    t = d.get("token") if isinstance(d.get("token"), str) else ""
    x = auth_tokens.unseal(cfg, "at", t[4:]) if t.startswith("vxa.") else auth_tokens.unseal(cfg, "rt", t[4:]) if t.startswith("vxr.") else None
    if x and isinstance(x.get("gi"), str) and (d.get("client_id") in (None, x.get("c"))):
        if not ended.end(x["gi"], int(time.time()) + auth_tokens.MAX_SECONDS):
            return oerr(h, 503, "temporarily_unavailable", "revoked here; try again so every replica stops it")
    return h.send(200, {}, headers=JSON_HDR)

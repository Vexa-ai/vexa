"""Stand-in for the operator's own OpenID Connect provider, shaped like ADFS: its ID token has no email_verified claim."""
import base64
import hashlib
import json
import os
import time
import urllib.parse
import uuid

KEY = None  # (n, e, d) of the signing key; server.py loads it when it serves this stand-in


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def int_bytes(n: int) -> bytes:
    return n.to_bytes((n.bit_length() + 7) // 8, "big")


# ── RSA for the IdP's RS256 ID tokens (PKCS#1 v1.5, SHA-256) ──────────────────────────────────────
def _der_ints(der: bytes) -> list:
    """The INTEGERs of a PKCS#1 RSAPrivateKey SEQUENCE: version, n, e, d, p, q, …"""
    def length(i):
        first = der[i]
        if first < 0x80:
            return first, i + 1
        k = first & 0x7F
        return int.from_bytes(der[i + 1:i + 1 + k], "big"), i + 1 + k
    assert der[0] == 0x30
    _, i = length(1)
    out = []
    while i < len(der):
        assert der[i] == 0x02
        n, i = length(i + 1)
        out.append(int.from_bytes(der[i:i + n], "big"))
        i += n
    return out


def load_rsa(path: str):
    pem = open(path).read()
    body = "".join(l for l in pem.splitlines() if l and not l.startswith("-----"))
    if "BEGIN RSA PRIVATE KEY" not in pem:
        raise SystemExit("idp: the signing key must be PKCS#1 (openssl genrsa -traditional)")
    _, n, e, d = _der_ints(base64.b64decode(body))[:4]
    return n, e, d


def rs256(n: int, d: int, signing_input: bytes) -> bytes:
    digest_info = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(signing_input).digest()
    k = (n.bit_length() + 7) // 8
    em = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + b"\x00" + digest_info
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


class IdentityProvider:
    CODES: dict = {}

    def issuer(self) -> str:
        return os.environ["IDP_ISSUER"].rstrip("/")

    def get_idp(self):
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        iss = self.issuer()
        if url.path.endswith("/.well-known/openid-configuration"):
            return self.send(200, {
                "issuer": iss, "authorization_endpoint": iss + "/authorize", "token_endpoint": iss + "/token",
                "jwks_uri": iss + "/keys", "userinfo_endpoint": iss + "/userinfo",
                "response_types_supported": ["code"], "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"],
                "scopes_supported": ["openid", "email", "profile", "allatclaims"],
                "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
                "code_challenge_methods_supported": ["S256"],
                # what ADFS advertises: no email_verified among the claims
                "claims_supported": ["sub", "iss", "aud", "exp", "iat", "nonce", "email", "name", "upn"]})
        if url.path.endswith("/keys"):
            n, e, _ = KEY
            return self.send(200, {"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256", "kid": "bank-profile",
                                             "n": b64u(int_bytes(n)), "e": b64u(int_bytes(e))}]})
        if url.path.endswith("/authorize"):
            # The person is already signed in to the directory: approve at once, as ADFS with
            # Windows integrated auth does.
            code = uuid.uuid4().hex
            IdentityProvider.CODES[code] = {"nonce": q.get("nonce"), "client_id": q.get("client_id"),
                                   "challenge": q.get("code_challenge"), "redirect_uri": q.get("redirect_uri")}
            sep = "&" if "?" in q["redirect_uri"] else "?"
            loc = q["redirect_uri"] + sep + urllib.parse.urlencode({"code": code, "state": q.get("state", "")})
            return self.send(302, b"", "text/plain", {"Location": loc})
        if url.path.endswith("/userinfo"):
            return self.send(200, {"sub": os.environ["IDP_SUB"]})
        self.send(404, {"error": "not_found"})

    def post_idp(self):
        if not self.path.endswith("/token"):
            return self.send(404, {"error": "not_found"})
        form = dict(urllib.parse.parse_qsl(self.body().decode()))
        auth = self.headers.get("Authorization", "")
        client_id, secret = form.get("client_id"), form.get("client_secret")
        if auth.startswith("Basic "):
            client_id, _, secret = base64.b64decode(auth[6:]).decode().partition(":")
            client_id, secret = urllib.parse.unquote(client_id), urllib.parse.unquote(secret)
        grant = IdentityProvider.CODES.pop(form.get("code", ""), None)
        if not grant or client_id != os.environ["IDP_CLIENT_ID"] or secret != os.environ["IDP_CLIENT_SECRET"]:
            return self.send(400, {"error": "invalid_grant"})
        if grant["challenge"]:
            verifier = form.get("code_verifier", "")
            if b64u(hashlib.sha256(verifier.encode()).digest()) != grant["challenge"]:
                return self.send(400, {"error": "invalid_grant", "error_description": "PKCE"})
        now = int(time.time())
        claims = {"iss": self.issuer(), "aud": client_id, "sub": os.environ["IDP_SUB"], "iat": now,
                  "exp": now + 600, "email": os.environ["IDP_EMAIL"], "name": os.environ["IDP_NAME"],
                  "upn": os.environ["IDP_EMAIL"]}
        if grant["nonce"]:
            claims["nonce"] = grant["nonce"]
        assert "email_verified" not in claims
        head = b64u(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "bank-profile"}).encode())
        payload = b64u(json.dumps(claims).encode())
        n, _, d = KEY
        sig = b64u(rs256(n, d, f"{head}.{payload}".encode()))
        self.send(200, {"access_token": uuid.uuid4().hex, "token_type": "Bearer", "expires_in": 600,
                        "id_token": f"{head}.{payload}.{sig}"}, headers={"Cache-Control": "no-store"})

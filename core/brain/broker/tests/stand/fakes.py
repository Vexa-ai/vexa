"""STAND ONLY: the outside world of a brain broker, faked.

* A fake Google on 127.0.0.2:443 with TLS (a throwaway CA the broker container trusts through
  SSL_CERT_FILE), answering as gmail.googleapis.com and oauth2.googleapis.com, which the container's
  /etc/hosts points there. It records every request (method, host, path, query) to RECORD.
* A fake brain core on 127.0.0.1:8000: GET /v1/node/<id> (Grants and their facts, newest first) and
  POST /v1/fact (the broker's grant_state facts); POST /stand/revoke/<id> writes a person's revoke.
No real Google, no real token, no real address: every mailbox is example.test.
"""
import base64, datetime, json, os, ssl, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

DIR = sys.argv[1]
RECORD = os.path.join(DIR, "gmail-record.jsonl")
LOCK = threading.Lock()
GRANTS = json.load(open(os.path.join(DIR, "grants.json")))      # {gid: {id, by, at, body}}
FACTS = {gid: [] for gid in GRANTS}                               # newest first
NEXT = [1]
ACCOUNT = {"scope": {}, "account": {}, "expires_in": {}}        # per code: what the fake consent grants
TOKENS = {}                                                       # access token -> {code, scope, account}
READ = "https://www.googleapis.com/auth/gmail.readonly"
COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
MAIL = {"m1": "Hello from a customer", "m2": "A note to the owner"}
MAIL_OF = {"info@example.test": {"m1"}, "owner@example.test": {"m2"}}    # each token sees only its own mailbox
HISTORY = [{"id": "101", "messagesAdded": [{"message": {"id": "m1"}}]}]


def ca_and_cert():
    def key(): return ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.timezone.utc)
    cak = key()
    caname = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "stand fake CA")])
    ca = (x509.CertificateBuilder().subject_name(caname).issuer_name(caname).public_key(cak.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(cak, hashes.SHA256()))
    k = key()
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "fake google")]))
            .issuer_name(caname).public_key(k.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("gmail.googleapis.com"),
                                                        x509.DNSName("oauth2.googleapis.com")]), critical=False)
            .sign(cak, hashes.SHA256()))
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM)
    open(os.path.join(DIR, "ca.pem"), "wb").write(pem(ca))
    open(os.path.join(DIR, "cert.pem"), "wb").write(pem(cert))
    open(os.path.join(DIR, "key.pem"), "wb").write(k.private_bytes(serialization.Encoding.PEM,
                                                                   serialization.PrivateFormat.PKCS8,
                                                                   serialization.NoEncryption()))


class Base(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))


class Google(Base):
    def token(self):
        auth = self.headers.get("Authorization", "")
        return TOKENS.get(auth[7:]) if auth.startswith("Bearer ") else None

    def record(self, extra=None):
        u = urllib.parse.urlsplit(self.path)
        t = self.token()
        with LOCK, open(RECORD, "a") as f:
            f.write(json.dumps({"t": time.time(), "method": self.command, "host": self.headers.get("Host", ""),
                                "path": u.path, "query": urllib.parse.parse_qs(u.query),
                                "code": t["code"] if t else None, **(extra or {})}) + "\n")
        return u

    def do_GET(self):
        u = self.record()
        t = self.token()
        if t is None:
            return self.send(401, {})
        me = "/gmail/v1/users/me"
        if u.path == me + "/profile":                     # either scope may read the profile
            return self.send(200, {"emailAddress": t["account"], "historyId": "200"})
        if t["scope"] != READ:                            # as Google: compose cannot read mail
            return self.send(403, {"error": {"errors": [{"reason": "insufficientPermissions"}]}})
        if u.path == me + "/history":
            return self.send(200, {"history": HISTORY, "historyId": "200"})
        if u.path == me + "/messages":
            return self.send(200, {"messages": [{"id": m} for m in MAIL]})
        if u.path.startswith(me + "/messages/"):
            mid = u.path.rsplit("/", 1)[1]
            if mid not in MAIL or mid not in MAIL_OF.get(t["account"], ()):
                return self.send(404, {})
            data = base64.urlsafe_b64encode(MAIL[mid].encode()).decode().rstrip("=")
            return self.send(200, {"id": mid, "threadId": "t" + mid, "labelIds": ["INBOX"], "payload": {
                "mimeType": "text/plain", "body": {"data": data},
                "headers": [{"name": "Authentication-Results", "value": "mx.google.com; spf=pass; dmarc=pass"},
                            {"name": "From", "value": "customer@example.test"},
                            {"name": "Message-ID", "value": "<%s@example.test>" % mid}]}})
        self.send(404, {})

    def do_POST(self):
        u = self.record()
        raw = self.body()
        form = urllib.parse.parse_qs(raw.decode()) if u.path in ("/token", "/revoke") else {}
        if u.path == "/revoke":
            tok = (form.get("token") or [""])[0]
            with LOCK, open(RECORD, "a") as f:
                f.write(json.dumps({"t": time.time(), "method": "POST", "path": "/revoked-token", "token": tok}) + "\n")
            return self.send(200, {})
        if u.path == "/token":
            if form.get("grant_type") == ["refresh_token"]:
                return self.send(400, {"error": "invalid_grant"})
            code = (form.get("code") or [""])[0]
            access = "stand-access-" + code
            TOKENS[access] = {"code": code, "scope": ACCOUNT["scope"].get(code), "account": ACCOUNT["account"].get(code)}
            return self.send(200, {"access_token": access, "refresh_token": "stand-refresh-" + code, "token_type": "Bearer",
                                   "expires_in": ACCOUNT["expires_in"].get(code, 3600), "scope": ACCOUNT["scope"].get(code)})
        t = self.token()
        if u.path == "/gmail/v1/users/me/drafts" and t is not None:
            if t["scope"] != COMPOSE:                     # as Google: readonly cannot write
                return self.send(403, {"error": {"errors": [{"reason": "insufficientPermissions"}]}})
            return self.send(200, {"id": "d1", "message": {"id": "md1", "threadId": "tm1"}})
        self.send(404, {})


class Core(Base):
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if not u.path.startswith("/v1/node/") or self.headers.get("Authorization") != "Bearer stand-core-token":
            return self.send(404 if self.headers.get("Authorization") else 401, {})
        gid = u.path.rsplit("/", 1)[1]
        if gid not in GRANTS:
            return self.send(404, {})
        n = GRANTS[gid]
        with LOCK:
            facts = list(FACTS[gid])
        self.send(200, {"id": gid, "by": n["by"], "at": n["at"], "body": json.dumps(n["body"]), "facts": facts,
                        "facts_next": None})

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        raw = self.body()
        if u.path == "/stand/scope":                      # the next consent for <code> grants <scope> as <account>
            d = json.loads(raw)
            ACCOUNT["scope"][d["code"]] = d["scope"]
            ACCOUNT["account"][d["code"]] = d["account"]
            ACCOUNT["expires_in"][d["code"]] = d.get("expires_in", 3600)
            return self.send(200, {})
        if u.path.startswith("/stand/revoke/"):
            gid = u.path.rsplit("/", 1)[1]
            with LOCK:
                FACTS[gid].insert(0, {"id": NEXT[0], "by": GRANTS[gid]["by"], "source": "stand",
                                      "body": {"kind": "grant", "state": "revoked",
                                               "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}})
                NEXT[0] += 1
            return self.send(200, {})
        if u.path == "/stand/facts":
            with LOCK:
                return self.send(200, FACTS)
        if u.path == "/v1/fact" and self.headers.get("Authorization") == "Bearer stand-core-token":
            d = json.loads(raw)
            with LOCK:
                FACTS[d["node"]].insert(0, {"id": NEXT[0], "by": os.environ["STAND_BROKER_ID"], "source": d["source"],
                                            "body": d["body"]})
                NEXT[0] += 1
            return self.send(201, {"node": d["node"], "id": NEXT[0] - 1})
        self.send(404, {})


if __name__ == "__main__":
    ca_and_cert()
    g = ThreadingHTTPServer(("127.0.0.2", 443), Google)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(os.path.join(DIR, "cert.pem"), os.path.join(DIR, "key.pem"))
    g.socket = ctx.wrap_socket(g.socket, server_side=True)
    threading.Thread(target=g.serve_forever, daemon=True).start()
    open(os.path.join(DIR, "fakes.ready"), "w").write("ok")
    ThreadingHTTPServer(("127.0.0.1", 8000), Core).serve_forever()

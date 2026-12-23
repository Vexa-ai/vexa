"""Stand-ins for what a locked-down cluster runs beside Vexa: python3 server.py <mode>.

  model  the language model             language_model.py
  stt    speech-to-text                 speech_to_text.py
  idp    the OpenID Connect provider    identity_provider.py
  scc    the admission control          admission.py
  lb     the TLS front                  load_balancer.py

Every mode serves HTTPS with the certificate in /tls (tls.crt, tls.key), issued by the run's own
certificate authority. Standard library only, so one stock python image runs them all.
"""
import json
import os
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import identity_provider
from admission import Admission
from language_model import LanguageModel
from load_balancer import LoadBalancer
from speech_to_text import SpeechToText

MODE = sys.argv[1] if len(sys.argv) > 1 else ""


class Handler(Admission, identity_provider.IdentityProvider, LanguageModel, LoadBalancer, SpeechToText,
              BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stdout.write("[%s] %s %s\n" % (MODE, self.address_string(), fmt % args))
        sys.stdout.flush()

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def send(self, code: int, payload, ctype="application/json", headers=None):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        getattr(self, "get_" + MODE)()

    def do_POST(self):
        getattr(self, "post_" + MODE)()

    def do_PUT(self):
        self.proxy()

    def do_DELETE(self):
        self.proxy()

    def do_PATCH(self):
        self.proxy()


if __name__ == "__main__":
    if MODE not in ("model", "stt", "idp", "scc", "lb"):
        raise SystemExit(__doc__)
    if MODE == "idp":
        identity_provider.KEY = identity_provider.load_rsa("/idp-key/key.pem")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/tls/tls.crt", "/tls/tls.key")
    srv = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8443"))), Handler)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    print(f"[{MODE}] listening on :{srv.server_address[1]}")
    sys.stdout.flush()
    srv.serve_forever()

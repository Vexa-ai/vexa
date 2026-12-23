"""The bank profile's stand-ins for what a bank runs beside Vexa: python3 stub.py <mode>.

  stt    a speech-to-text endpoint (OpenAI audio/transcriptions shape)
  scc    an admission webhook that does to a Pod what OpenShift's restricted-v2 SCC does

Every mode serves HTTPS with the certificate in /tls (tls.crt, tls.key), issued by the profile's
corporate CA. Standard library only, so one stock python image runs both.
"""
import base64
import json
import os
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = sys.argv[1] if len(sys.argv) > 1 else ""


class Handler(BaseHTTPRequestHandler):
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

    # ── stt ─────────────────────────────────────────────────────────────────────────────────────
    def get_stt(self):
        self.send(200, {"status": "ok", "service": "bank-profile stt stub"})

    def post_stt(self):
        self.body()
        self.send(200, {"text": "bank profile stub transcript", "language": "en", "segments": [
            {"id": 0, "start": 0.0, "end": 1.0, "text": "bank profile stub transcript"}]})

    # ── scc: OpenShift restricted-v2, as an admission webhook ─────────────────────────────────────
    def get_scc(self):
        self.send(200, {"ok": True})

    def post_scc(self):
        review = json.loads(self.body())
        req = review["request"]
        allowed, message, patch = scc_admit(req["object"])
        resp = {"uid": req["uid"], "allowed": allowed}
        if not allowed:
            resp["status"] = {"code": 403, "message": message}
        elif patch:
            resp["patchType"] = "JSONPatch"
            resp["patch"] = base64.b64encode(json.dumps(patch).encode()).decode()
        print("[scc] %s %s/%s %s" % ("ADMIT" if allowed else "DENY", req.get("namespace"),
                                     req["object"].get("metadata", {}).get("name") or
                                     req["object"].get("metadata", {}).get("generateName"), message))
        sys.stdout.flush()
        self.send(200, {"apiVersion": "admission.k8s.io/v1", "kind": "AdmissionReview", "response": resp})


def scc_admit(pod: dict):
    """restricted-v2 (OpenShift 4.11+): refuse what it refuses, then inject what it injects.

    The namespace's uid range starts at SCC_UID (random per profile run, like OpenShift's
    openshift.io/sa.scc.uid-range annotation) and is 10000 wide. Containers named in SCC_RO get a
    read-only root filesystem: the containers the chart itself renders read-only."""
    uid = int(os.environ["SCC_UID"])
    ro = {c for c in os.environ.get("SCC_RO", "").split(",") if c}
    spec = pod["spec"]
    psc = dict(spec.get("securityContext") or {})
    problems = []
    for key in ("hostNetwork", "hostPID", "hostIPC"):
        if spec.get(key):
            problems.append(f"{key} is not allowed")
    for v in spec.get("volumes") or []:
        if "hostPath" in v:
            problems.append(f"volume {v['name']}: hostPath is not allowed")
    def in_range(u):
        return u is None or uid <= int(u) < uid + 10000
    if not in_range(psc.get("runAsUser")):
        problems.append(f"pod runAsUser {psc.get('runAsUser')} is outside the range [{uid}, {uid + 9999}]")
    if psc.get("fsGroup") is not None and not in_range(psc.get("fsGroup")):
        problems.append(f"fsGroup {psc.get('fsGroup')} is outside the range [{uid}, {uid + 9999}]")
    seccomp = (psc.get("seccompProfile") or {}).get("type")
    if seccomp not in (None, "RuntimeDefault"):
        problems.append(f"pod seccomp {seccomp} is not allowed (runtime/default only)")
    patch = []
    groups = [("containers", c) for c in spec.get("containers") or []] + \
             [("initContainers", c) for c in spec.get("initContainers") or []]
    idx = {"containers": 0, "initContainers": 0}
    for kind, c in groups:
        i = idx[kind]
        idx[kind] += 1
        sc = dict(c.get("securityContext") or {})
        name = c.get("name")
        if sc.get("privileged"):
            problems.append(f"container {name}: privileged is not allowed")
        if sc.get("allowPrivilegeEscalation") is True:
            problems.append(f"container {name}: allowPrivilegeEscalation true is not allowed")
        added = [a for a in ((sc.get("capabilities") or {}).get("add") or []) if a != "NET_BIND_SERVICE"]
        if added:
            problems.append(f"container {name}: capabilities {added} may not be added")
        if not in_range(sc.get("runAsUser")):
            problems.append(f"container {name}: runAsUser {sc.get('runAsUser')} is outside the range "
                            f"[{uid}, {uid + 9999}]")
        cseccomp = (sc.get("seccompProfile") or {}).get("type")
        if cseccomp not in (None, "RuntimeDefault"):
            problems.append(f"container {name}: seccomp {cseccomp} is not allowed (runtime/default only)")
        sc.setdefault("runAsUser", uid)
        sc["runAsNonRoot"] = True
        sc["allowPrivilegeEscalation"] = False
        caps = dict(sc.get("capabilities") or {})
        caps["drop"] = ["ALL"]
        sc["capabilities"] = caps
        if name in ro:
            sc["readOnlyRootFilesystem"] = True
        patch.append({"op": "add", "path": f"/spec/{kind}/{i}/securityContext", "value": sc})
    if problems:
        return False, "unable to validate against restricted-v2: " + "; ".join(problems), None
    psc.setdefault("fsGroup", uid)
    psc["runAsNonRoot"] = True
    psc["seccompProfile"] = {"type": "RuntimeDefault"}
    patch.insert(0, {"op": "add", "path": "/spec/securityContext", "value": psc})
    return True, f"uid {uid}", patch


if __name__ == "__main__":
    if MODE not in ("stt", "scc"):
        raise SystemExit(__doc__)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/tls/tls.crt", "/tls/tls.key")
    srv = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8443"))), Handler)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    print(f"[{MODE}] listening on :{srv.server_address[1]}")
    sys.stdout.flush()
    srv.serve_forever()

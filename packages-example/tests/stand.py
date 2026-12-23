"""The page over the fixture records, with no brain and no sign-in provider: for looking at a change to 1_shell/ui.

    python3 packages-example/tests/stand.py [port]        then open http://127.0.0.1:<port>/panel

It answers the few reads the page makes, in the shape the core answers them. It decides no rights and keeps nothing.
"""
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from test_packages import NAMES, PACKAGES, compiled, load

AT = "2026-01-05T11:00:00+00:00"
PARTS = {name: compiled(name) for name in NAMES}
FIXTURES = load("fixtures.json")
UI = os.path.join(PACKAGES, "1_shell", "ui")
STATE = {"signed_in": False}


def node(key, body, vouched=False):
    return {"id": key, "rev": 1, "by": "stand", "at": AT, "vouched": vouched, "body": json.dumps(body)}


RECORDS = {key: node(key, body) for key, body in FIXTURES["records"].items()}
RECORDS.update({"many%02d" % i: node("many%02d" % i, {"kind": "Company", "name": "Company %02d" % i}) for i in range(60)})
RECORDS["note"] = node("note", {"kind": "Note", "name": "A kind with no page", "pages": 3, "tags": ["a", "b"]})
for name in NAMES:
    release = PARTS[name]["release.json"]
    RECORDS["installed-" + name] = node("installed-" + name, {"kind": "Installed", "package": release["package"],
                                                              "sidebar": release["sidebar"]}, vouched=True)
RECORDS["forged"] = node("forged", {"kind": "Installed", "package": "Forged", "sidebar": [
    {"section": "Forged", "entries": [{"label": "Never shown", "kind": "Note"}]}]})
TYPES = {"type:" + body["name"]: node("type:" + body["name"], body, vouched=True)
         for parts in PARTS.values() for path, body in parts.items() if path.startswith("types/") and "seed" not in path}


def find(q):
    of_kind = [r for r in RECORDS.values() if json.loads(r["body"])["kind"] == q["kind"]]
    start, lim = int(q.get("cursor", 0)), int(q["lim"])
    out = {"results": of_kind[start:start + lim]}
    return dict(out, cursor=str(start + lim)) if len(of_kind) > start + lim else out


def nodes(q):
    known, asked = (TYPES, [q["key"]]) if "key" in q else (RECORDS, q["ids"].split(","))
    return {"nodes": [known[k] for k in asked if k in known], "missing": [k for k in asked if k not in known]}


def one(key):
    if key not in RECORDS:
        return None
    links = [{"kind": code, "dir": "out", "id": dst, "node": RECORDS[dst]} for src, code, dst in FIXTURES["links"] if src == key]
    links += [{"kind": code, "dir": "in", "id": src, "node": RECORDS[src]} for src, code, dst in FIXTURES["links"] if dst == key]
    return dict(RECORDS[key], facts=[], links=links, links_next=None)


class Stand(BaseHTTPRequestHandler):
    def answer(self, body, status=200, kind="application/json", headers=()):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(raw))), *headers):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        at = urlsplit(self.path)
        path, q = unquote(at.path), {k: v[0] for k, v in parse_qs(at.query).items()}
        if path == "/api/auth/providers":
            return self.answer({p: {"id": p, "name": p.title(), "signinUrl": "/api/auth/signin/" + p} for p in ("example", "other")})
        if path.startswith("/api/auth/signin/"):
            STATE["signed_in"] = True
            return self.answer(b"", 302, headers=[("Location", q.get("callbackUrl", "/panel"))])
        if path.startswith("/v1/"):
            if not STATE["signed_in"]:
                return self.answer({"error": "sign in"}, 401)
            got = ({"caller": "ann", "node": {"body": json.dumps({"name": "Ann"}), "rev": 1}} if path == "/v1/whoami" else
                   find(q) if path == "/v1/find" else nodes(q) if path == "/v1/nodes" else one(path.rpartition("/")[2]))
            return self.answer(got) if got else self.answer({"error": "not found"}, 404)
        if path in ("/icons.json", "/components.json"):
            return self.answer(PARTS["shell"]["contracts/" + ("icons.json" if path == "/icons.json" else "composition.v1/components.json")])
        name = path.lstrip("/") if path in ("/read.js", "/shell.js", "/shell.css") else "host.html"
        with open(os.path.join(UI, name), "rb") as f:
            return self.answer(f.read(), kind=mimetypes.guess_type(name)[0] or "text/plain", headers=[("Content-Security-Policy", CSP)])

    def do_POST(self):
        STATE["signed_in"] = False
        self.answer({})

    def log_message(self, *_):
        pass


# The policy the core serves the page under, but for the addresses this page does not use.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
       "form-action 'self'; base-uri 'none'")

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8931
    print("http://127.0.0.1:%d/panel" % port, flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Stand).serve_forever()

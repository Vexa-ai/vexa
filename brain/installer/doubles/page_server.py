"""A plain page (the small Shell in pkg/tests/small) over made-up records, on this machine only, for looking at a change in a browser.

It answers the few reads the page makes, in the shape the core answers them, with a sign-in that always says yes. It decides no
rights and keeps nothing.
"""
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

AT = "2026-01-05T11:00:00+00:00"
# The policy the core serves the page under, but for the addresses this page does not use.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
       "form-action 'self'; base-uri 'none'")


def node(key, body, vouched=False):
    return {"id": key, "rev": 1, "by": "stand", "at": AT, "vouched": vouched, "body": json.dumps(body)}


def shown(parts, case):
    """the records the page may ask for: the case's own; sixty companies, so a list has a second page; a kind with no page; what
    each package's install leaves; and an install record that is not the operator's, which the page must not follow"""
    records = {key: node(key, body) for key, body in case["records"].items()}
    records.update({"many%02d" % i: node("many%02d" % i, {"kind": "Company", "name": "Company %02d" % i}) for i in range(60)})
    records["note"] = node("note", {"kind": "Note", "name": "A kind with no page", "pages": 3, "tags": ["a", "b"]})
    for name, held in parts.items():
        release = held["release.json"]
        records["installed-" + name] = node("installed-" + name, {"kind": "Installed", "package": release["package"],
                                                                  "sidebar": release["sidebar"]}, vouched=True)
    records["forged"] = node("forged", {"kind": "Installed", "package": "Forged", "sidebar": [
        {"section": "Forged", "entries": [{"label": "Never shown", "kind": "Note"}]}]})
    return records


def door(parts, case, ui):
    """the request handler over these packages' parts ({package: {path: body}}), one case's records and the page's folder"""
    records, links, state = shown(parts, case), case["links"], {"signed_in": False}
    types = {"type:" + body["name"]: node("type:" + body["name"], body, vouched=True)
             for held in parts.values() for path, body in held.items() if path.startswith("types/") and "seed" not in path}

    def find(q):
        of_kind = [r for r in records.values() if json.loads(r["body"])["kind"] == q["kind"]]
        start, lim = int(q.get("cursor", 0)), int(q["lim"])
        out = {"results": of_kind[start:start + lim]}
        return dict(out, cursor=str(start + lim)) if len(of_kind) > start + lim else out

    def nodes(q):
        known, asked = (types, [q["key"]]) if "key" in q else (records, q["ids"].split(","))
        return {"nodes": [known[k] for k in asked if k in known], "missing": [k for k in asked if k not in known]}

    def one(key):
        if key not in records:
            return None
        links = [{"kind": code, "dir": "out", "id": dst, "node": records[dst]} for src, code, dst in links if src == key]
        links += [{"kind": code, "dir": "in", "id": src, "node": records[src]} for src, code, dst in links if dst == key]
        return dict(records[key], facts=[], links=links, links_next=None)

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
                state["signed_in"] = True
                return self.answer(b"", 302, headers=[("Location", q.get("callbackUrl", "/panel"))])
            if path.startswith("/v1/"):
                if not state["signed_in"]:
                    return self.answer({"error": "sign in"}, 401)
                got = ({"caller": "priya", "node": {"body": json.dumps({"name": "Priya"}), "rev": 1}} if path == "/v1/whoami" else
                       find(q) if path == "/v1/find" else nodes(q) if path == "/v1/nodes" else one(path.rpartition("/")[2]))
                return self.answer(got) if got else self.answer({"error": "not found"}, 404)
            if path in ("/icons.json", "/components.json"):
                return self.answer(parts["shell"]["contracts/" + ("icons.json" if path == "/icons.json" else "composition.v1/components.json")])
            name = path.lstrip("/") if path in ("/read.js", "/shell.js", "/shell.css") else "host.html"
            with open(os.path.join(ui, name), "rb") as f:
                return self.answer(f.read(), kind=mimetypes.guess_type(name)[0] or "text/plain", headers=[("Content-Security-Policy", CSP)])

        def do_POST(self):
            state["signed_in"] = False
            self.answer({})

        def log_message(self, *_):
            pass

    return Stand


def serve(parts, case, ui, port=8931):
    """http://127.0.0.1:<port>/panel, until it is stopped"""
    print("http://127.0.0.1:%d/panel" % port, flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), door(parts, case, ui)).serve_forever()

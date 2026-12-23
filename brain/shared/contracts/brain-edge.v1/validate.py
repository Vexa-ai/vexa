#!/usr/bin/env python3
"""brain-edge.v1 checks.
  python3 validate.py                                   schema: edge.json is an Edge, every golden a Case
  python3 validate.py --render <render.yaml>            and the render agrees with the contract IN BOTH DIRECTIONS: ConfigMap brain-edge's
                                                        Caddyfile names exactly the contract's host, upstream, allow list, refuse list, the 400 for a
                                                        non-absolute target first and a final 404, its limits, protocols, strict SNI, HSTS and log;
                                                        the render's brain-edge* objects are exactly "touches", none names a Secret
  python3 validate.py --live <ip> <port> [--render ...] and every golden is SENT to the real edge (raw request line over TLS, SNI = the host,
                                                        HTTP/1.1) and judged by who answered: "brain" = the response carries the core's
                                                        X-Request-Id (brain-api stamps every routed answer) or, for its unrouted CORS preflight, Access-Control-Allow-Origin;
                                                        edge-NNN = that status with neither.
There is no imitation of Caddy's matcher here: cases are decided by the running edge."""
import json, os, re, socket, ssl, sys
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
H = os.path.dirname(os.path.abspath(__file__)); S = json.load(open(os.path.join(H, "brain-edge.schema.json")))
Draft202012Validator.check_schema(S); reg = Registry().with_resource(S["$id"], Resource.from_contents(S))
def check(shape, d): return [e.message for e in Draft202012Validator({"$ref": S["$id"] + "#/$defs/" + shape}, registry=reg).iter_errors(d)]
E = json.load(open(os.path.join(H, "edge.json"))); bad = 0
def out(ok, what): global bad; print(("  ok  " if ok else "  BAD ") + what); bad += (not ok)
out(not check("Edge", E), "edge.json is an Edge " + "; ".join(check("Edge", E)))
cases = []
for f in sorted(n for n in os.listdir(os.path.join(H, "golden")) if n.endswith(".json")):
    d = json.load(open(os.path.join(H, "golden", f))); e = check(f.split(".")[0], d); cases.append((f, d))
    if e: out(False, f + ": " + "; ".join(e))
out(True, "%d golden cases conform" % len(cases)) if not bad else None
a = sys.argv[1:]
if "--render" in a:
    import yaml
    docs = [d for d in yaml.safe_load_all(open(a[a.index("--render") + 1])) if d]
    cm = [d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "brain-edge"]
    out(len(cm) == 1, "the render has ConfigMap brain-edge")
    cf = cm[0]["data"]["Caddyfile"] if cm else ""
    out(re.findall(r"(?m)^(\S+) \{$", cf) == ["(accesslog)", "http://" + E["host"], "http://", E["host"]],
        "blocks: the (accesslog) snippet, sites http://%s (redirect), http:// (404), %s" % (E["host"], E["host"]))
    ups = re.findall(r"reverse_proxy (@\w+) (\S+) \{", cf)
    want_up = "%s:%d" % (E["upstream"]["service"], E["upstream"]["port"])
    out(ups == [("@doors", want_up)], "the only forward: @doors to %s: %s" % (want_up, ups))
    m = re.search(r"@doors path ([^\n#]+)", cf); doors = m.group(1).split() if m else []
    allow = [r["path"] for r in E["allow"]]
    out(sorted(doors) == sorted(allow), "allow list = the contract's, both ways: %s" % doors)
    m = re.search(r"@refused path ([^\n]+)\n", cf); refused = m.group(1).split() if m else []
    out(sorted(refused) == sorted(r["path"] for r in E["refuse"]), "refuse list = the contract's, both ways")
    # the route's handlers in order, whatever the indentation (tabs or spaces): the respond and reverse_proxy lines inside "route {"
    body = cf.split("route {", 1)[1] if "route {" in cf else ""
    steps = [l.split()[0:2] for l in (x.strip() for x in body.split("\n")) if l.startswith(("respond ", "reverse_proxy "))]
    out(steps == [["respond", "@notorigin"], ["respond", "@refused"], ["reverse_proxy", "@doors"], ["respond", "404"]],
        "route order: 400 non-absolute target, 404 refused, forward the doors, 404 everything else: %s" % steps)
    out("@notorigin not path /*" in cf and "respond @notorigin 400" in cf, "a target that is not an absolute path: 400")
    for k, v in [("max_size", E["limits"]["max_request_body"]), ("response_header_timeout", E["limits"]["response_header_timeout"]),
                 ("read_header", E["limits"]["read_header_timeout"]), ("idle", E["limits"]["idle_timeout"])]:
        out(re.search(r"\b%s %s\b" % (k, re.escape(v)), cf) is not None, "%s %s" % (k, v))
    out("protocols h1 h2" in cf and "strict_sni_host on" in cf and "Strict-Transport-Security" in cf, "h1/h2 only, strict SNI, HSTS")
    out(cf.count("import accesslog") == 2 and 'request>uri regexp "\\?.*$" ""' in cf and "request>headers>Referer delete" in cf and "header_up" not in cf,
        "an access log on both sites without query strings or Referer; no header_up")
    out("rate_limit" not in cf, "no rate limit (the contract says null)")
    objs = sorted("%s %s" % (d["kind"], d["metadata"]["name"]) for d in docs if d["metadata"]["name"].startswith("brain-edge"))
    want = sorted(re.sub(r" \(.*\)$", "", t) for t in E["touches"] if "brain-edge" in t)
    out(objs == want, "the render's brain-edge objects = the contract's touches: %s" % objs)
    npa = [d for d in docs if d["kind"] == "NetworkPolicy" and d["metadata"]["name"] == "brain-api"]
    peers = [p.get("podSelector", {}).get("matchLabels", {}) for p in npa[0]["spec"]["ingress"][0]["from"]] if npa else []
    out({"app.kubernetes.io/instance": "brain", "app.kubernetes.io/component": "brain-edge"} in peers, "brain-api admits the edge's pods")
    out(not [1 for d in docs if d["metadata"]["name"].startswith("brain-edge") and re.search(r"secret(?:Name|KeyRef)", json.dumps(d))], "no brain-edge object names a Secret")
if "--live" in a:
    ip, port = a[a.index("--live") + 1], int(a[a.index("--live") + 2])
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE; ctx.set_alpn_protocols(["http/1.1"])
    for f, c in cases:
        s = ctx.wrap_socket(socket.create_connection((ip, port), timeout=10), server_hostname=E["host"])
        body = b"{}" if c["method"] in ("POST", "PUT") else b""
        s.sendall(("%s %s HTTP/1.1\r\nHost: %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
                   % (c["method"], c["target"], c.get("host", E["host"]), len(body))).encode() + body)
        r = b""
        try:
            while b"\r\n\r\n" not in r:
                x = s.recv(4096)
                if not x: break
                r += x
        except socket.timeout: pass
        s.close()
        head = r.split(b"\r\n\r\n")[0].decode(errors="replace"); st = (head.split(" ") + ["", ""])[1]
        # who answered: brain-api stamps X-Request-Id on every routed answer; its CORS preflight (OPTIONS /api/*, not routed) carries
        # Access-Control-Allow-Origin instead. The edge sets neither.
        rid = re.search(r"(?im)^(x-request-id|access-control-allow-origin):", head) is not None
        got = "brain" if rid else "edge-" + st
        out(got == c["expect"], "%s %s %s%s -> %s (status %s)" % (f, c["method"], c["target"], (" Host " + c["host"]) if c.get("host") else "", got, st))
print("brain-edge.v1: " + ("%d FAILED" % bad if bad else "every check holds")); sys.exit(1 if bad else 0)

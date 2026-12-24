# brain-edge.v1 · the brain's own front door · UNSEALED (22 Nov 2026) · changed 9 Dec 2026: every path not refused is forwarded

One public hostname (`host` in `edge.json`: each deployment's own, `brain.example.com` here), served by the brain's OWN small Caddy behind its OWN cloud load balancer. It forwards ONLY the doors on its
allow list to the core's one door (`upstream`: the core's service in the deployment's own namespace, port 8080, trusting the one key it already
has). No other front door is touched. The source of truth is `edge.json`; `brain-edge.schema.json` fixes its
shape; `golden/` holds 42 request cases, each a raw request line and who must answer it.

| What | The contract |
|---|---|
| Order (one `route`, first match wins) | (1) a request target that is not an absolute path (opaque `http:x://y/…`, authority-form, CONNECT): **400 at the edge**; (2) a refused path: **404 at the edge**; (3) an allowed door: forwarded; (4) anything else: **404 at the edge** |
| Allowed (forwarded) | `/healthz`, `/readyz`, `/v1/*` (sealed doors 3-24), `/mcp` (25-26), `/api/*` (29, 32-33), `/app`, `/panel`, `/panel/*` (28), and the shell's only two root-named files `/icon.svg`, `/vexa-logo.svg` (30; `seeds/shell/build/paths.json` names no other path outside `/panel`); since 9 Dec 2026 also the MCP connector's five OAuth `/.well-known/*` paths (in the chart before, now in the contract), `/` and `/*` (every path not refused) |
| Refused (404) | `/ops`, `/ops/*`, `/dev`, `/dev/*`, `/api/internal`, `/api/internal/*` (the path is cleaned and decoded first; matching ignores case) |
| Not passed | nothing since 9 Dec 2026: `/` and `/*` are allowed, so every path that is not refused reaches the core, which serves what web.shell / web:paths name and answers 404 for the rest |
| Open without a token | `/healthz` (build id), `/readyz` (schema step), **`/v1/health` (version and the operator's person id)**, `/v1/bytes/{id}` (a node shared with "all"; none today), `/api/*` (declared answers only; none today), `OPTIONS /api/*` (CORS 204), `/panel*` (503 from the core while "all" is empty; that text names a core script, which is core-side and the core is sealed) |
| Identity | none of its own: the core's bearer check (Ed25519, BRAIN_PUBKEY) is the only one; tokens have no audience or revocation |
| TLS | its own Caddy; Let's Encrypt (HTTP-01 / TLS-ALPN) on the first handshake once DNS points at its load balancer; certificates on its own volume, never a Secret; HTTP/1.1 and HTTP/2 only; Host must equal the TLS name (421); HSTS max-age one year; http → 308 https; any other Host on port 80 → 404 |
| Limits | body 4 MB (413 above); response headers within 60 s (> the 25 s `GET /v1/stream` long-poll); `GET /mcp` event streams stay open (≤ 600 s by the core); read-header 10 s; idle 5 m; open streams survive a config reload for 5 m |
| Rate limit | **none exists** (`rate_limit: null`) |
| Access log | one JSON line per request on the edge's stdout; the URI is logged **without its query string** and the Referer is not logged (the forwarded request is unchanged); the client address is the load balancer's view (no PROXY protocol yet) |
| Objects it adds | ConfigMap, Deployment, Service (type LoadBalancer), PVC, NetworkPolicy `brain-edge`; one ingress peer (the edge's pods) on NetworkPolicy `brain-api` |

**Checks:** `python3 validate.py` (schema) · `--render <render.yaml>` (the Caddyfile and objects agree with the contract both ways) ·
`--live <ip> <port>` (every golden is SENT to the running edge over TLS as a raw HTTP/1.1 request line; "brain" means the answer carries the
core's `X-Request-Id` (brain-api stamps every routed answer) or, for its unrouted CORS preflight, `Access-Control-Allow-Origin`; "edge-NNN" means that status with neither). No imitation of Caddy's matcher.

**Limits before real people** (stated, not fixed here): no rate or connection limit; client addresses not logged (PROXY protocol);
the edge is one replica; anonymous requests share brain-api's 3-connection pool with `/readyz`; tokens have no audience or revocation;
the edge's 80/443 egress (for ACME) has no destination limit and two shared namespace egress rules still select it.

**Rule:** if the load balancer is ever removed, remove the DNS record **first** (otherwise the next holder of its address could obtain a
certificate for your host).

**Seal:** `SEAL` pins the sha256 of every file here. Any change is a new version or a reviewed reseal.

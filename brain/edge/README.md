# Edge

Edge is the brain's one door to the internet: it ends TLS, answers what must not go further, and passes the rest on.

## Why it exists

The Core and the Broker trust their network. If either faced the internet, the operator's paths would be reachable, and certificates,
size limits and the access log would have to live inside both. Edge keeps that in one place, and it is configuration, not a program.

## The picture

```
https://brain.example.test
   ├─ no path in the address      400  answered here
   ├─ /ops /dev /api/internal     404  answered here
   ├─ /hooks/*                    ──> the Broker
   └─ everything else             ──> the Core, which answers 404 to what it does not know
```

## How it works

For example: a mail service posts an event to `https://brain.example.test/hooks/hk_1`.

1. TLS ends here. The Host must be the name the handshake asked for, else 421. Plain http is sent to https with 308.
2. A body sent to the Broker may hold 256 KB. An agent's call (`POST /mcp`) and an install of packages (`POST /v1/apply`) may hold 8 MiB each, any other request 4 MB; over that, 413.
3. What the client says of its own address is dropped. Edge writes `X-Forwarded-For` itself, from the connection. `CF-Connecting-IP`
   goes on, since the Core counts sign-in attempts by it: behind no such proxy, a client can choose what it is counted by.
4. The path is decoded, cleaned and compared without case. The first rule that matches answers: here, the Broker.
5. One JSON line goes to the log: method, path, status, times and the client's address. No header and no query of a request is ever
   written, here or in Edge's own lines at any level, since each may hold a key or a sign-in code. When the Core or the Broker answers
   with something that is not HTTP, the error line quotes the part that could not be read.

**It is a refuse list.** A new page of a package works at once, because Edge does not have to know it. The price: a new path that must stay
inside has to be put on the list. Only the confirm host has an allow list, because its whole surface is five paths.

Two more kinds of host can be switched on:

| Host | File | What it serves |
|---|---|---|
| the brain's own | [`hosts/brain.caddy`](hosts/brain.caddy) | always on |
| confirm | [`hosts/confirm.caddy`](hosts/confirm.caddy) | the page where a person confirms a request, on an origin of its own |
| published | [`hosts/published.caddy`](hosts/published.caddy) | pages people publish on names of their own; a certificate is ordered only when the Core says the name is published |

## The tree

```
edge/
  README.md            this page
  Caddyfile            TLS, time limits, the log, what every host does first, and which hosts are on
  hosts/
    brain.caddy        the brain's own host: limits, the refuse list, who answers
    confirm.caddy      the confirm host: an allow list
    published.caddy    published hosts, and the question before a certificate
  Dockerfile           Caddy, compiled from its released source, with this configuration inside
  main.go              the publisher's own: Caddy with its standard modules
  tests/
    cases.json         every request and who must answer it
    upstreams.caddy    a Core and a Broker that only say their own name
    send.py            sends the cases as raw bytes and judges the answers
    run.sh             one command: check, start, send, stop
```

## Settings

The rules are in the image. A deployment gives names, addresses and four switches.

| Variable | Default | What it does |
|---|---|---|
| `EDGE_HOST` | required | the brain's own host name |
| `EDGE_CORE` | required | the Core's address, `core:8080` |
| `EDGE_CONNECTIONS` | `on` | `off`: there is no Broker; `/hooks/*` goes to the Core, which answers 404 |
| `EDGE_BROKER` | required with that switch | the Broker's address, `broker:8100` |
| `EDGE_CONFIRM` | `off` | `on`: serve the confirm host |
| `EDGE_CONFIRM_HOST`, `EDGE_CORE_CONFIRM` | with that switch | its name, and the Core's port for it |
| `EDGE_PUBLISHED` | `off` | `on`: serve published hosts |
| `EDGE_CORE_WEB` | `core:8081` | the Core's port for published pages |
| `EDGE_PAGES` | `off` | `on`: serve the addresses of people's pages; the Core needs the same host as `BRAIN_PAGES_HOST` |
| `EDGE_PAGES_HOST` | with that switch | the host above them, of another site than `EDGE_HOST` |
| `EDGE_PAGES_CERTIFICATE`, `EDGE_PAGES_KEY` | `/certificates/pages.crt`, `.key` | the files of the one certificate for `*.` that host; not read with `EDGE_CERTIFICATES=local` |
| `EDGE_CERTIFICATES` | `public` | `public`: from a public issuer. `local`: from an issuer of our own, for a stand; the machine's own list of trusted issuers is left alone |
| `EDGE_MAX_BODY` | `4MB` | the largest ordinary request |
| `EDGE_HEADER_TIMEOUT` | `60s` | how long the Core may take to its first answer; longer than the longest wait of a stream |

Any other value of a switch names a block that does not exist, and Edge refuses to start.
An empty address does not stop it: requests that would go there are answered 503, and nothing is opened.

**A change without a gap.** Edge watches its configuration. On a cluster the chart lays these same files over the image's, with the names
and addresses already filled in. So a new host or a changed rule is taken within a minute or two, no connection is refused, and an open
stream has five more minutes. One thing to know: files that cannot be read as a configuration are not taken, the old one goes on, and Edge
then stops watching until it is started again. `tests/run.sh --check` reads them first.

## Doors and seams

| Direction | The other side | What holds it |
|---|---|---|
| in | browsers, agents over MCP, services that send events | [`tests/cases.json`](tests/cases.json) |
| out | the Core: requests as they came, with `X-Forwarded-For` | [`tests/cases.json`](tests/cases.json); the calls themselves are `api.v1` |
| out | the Core: `GET /.well-known/vexa-host?domain=`, 200 or 404 | the case "no certificate for a name that is not ours" |
| out | the Broker: `/hooks/*` | [`tests/cases.json`](tests/cases.json); the calls themselves are `broker.v1` |
| out | the certificate issuer | certificates and their keys rest on a volume at `/data` |

## What it does not do

- It does not know who is calling. The Core and the Broker do.
- It does not limit how often anyone calls.
- It does not see past a load balancer that hides the client: then every client has the balancer's address.
- It does not run twice. The certificates have one writer, so a new image, unlike a new configuration, means a few seconds without a door.
- It serves no page of its own.

## The image

Caddy is compiled here from its released source with Go and three modules pinned to versions that carry their security fixes. When a
Caddy release carries them, the image goes back to the publisher's own. The binary asks for no file capability, since Edge listens above
port 1024 and the chart runs it with no privileges.

## Run and check it alone

```
tests/run.sh            check the configuration, run it in its eight forms between stand-ins, send every case
tests/run.sh --check    only check it; nothing is started
```

It needs `caddy` and `python3`, and neither a database nor the internet.

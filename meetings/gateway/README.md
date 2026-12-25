# Gateway

The Gateway is the one door of meetings: every call from a client enters here, is checked, and is passed on to the
service that answers it.

## Why it exists

Without it, every service would have to check API keys itself, and a client would have to know each service's address.
The Gateway does the checking once, in one place:

- It keeps one route table that says who may call what. A route with no row in the table is refused.
- It asks Identity whose key a call carries, and refuses a call with no key, an unknown key or a key without the scope
  the row requires.
- It signs the caller's identity onto the call, so the service behind it can believe who is calling. Only the Gateway
  holds the signing key.
- It names the hop that failed when a service does not answer, so nobody blames the caller's key.

## How it works

1. A client sends a call. Two guards run before anything else: an over-size body is refused, and the call gets a trace
   id that ties its log lines together.
2. The **route table** gives the row the call matches: the method, the path, and the scopes a key needs. The rows are read at
   start from the `routes.v1.json` each service declares. The Gateway refuses to start if it serves a route that has
   no row.
3. **Admission** asks Identity whose key this is. No key or an unknown key is a 401. If Identity cannot be reached the
   answer is a 503 the client can retry, never a 401. Then the caller's rate limit and the row's rules are checked: a
   key without a required scope is a 403.
4. Admission builds the headers for the next hop: the caller's own headers minus every header a service reads as
   authority, plus the signed identity and the trace id.
5. **Forward** sends the call to the service behind the row, for most rows the Meeting API. If the service is slow the
   answer is a 504; if it cannot be reached, a 502.
6. The service's status and body go back to the client unchanged.

Two things do not follow steps 2 to 6:

- `POST /connect` is forwarded with no key, because the sign-in token in its body is the only credential. Identity
  verifies it. The Gateway caps the body and the calls from each address.
- A websocket is admitted once, when it opens. On `/ws` a client subscribes to meetings and receives their live
  transcript, bot status and chat, which the Gateway reads from Valkey. The Meeting API authorizes every subscription,
  and again while it streams.

**Service door** exists only where a separate flows engine runs beside this release and its key is set. The engine and the
services reach each other through it, on its own port, by a closed list of calls; without the key there is no port and no
door.

Inside, each part may use only the parts below it: `app.py` wires `routing`, which uses `forward` and `admission`.

**Logs** writes one structured line per event and removes any key from a logged address.

## The tree

```
meetings/gateway/
├── README.md                 this page
├── account/                  the route manifest of the hosted /account/* door; no code
├── vexa_gateway/             the service's package
│   ├── __init__.py           the package's front door: create_app, run_multiplex, the route table, the ports
│   ├── __main__.py           python -m vexa_gateway: serve the Gateway
│   ├── app.py                create_app: puts the parts together; refuses to start with a route that has no row
│   ├── ports.py              what the Gateway needs from outside, as interfaces: Identity, the services behind it, the bus
│   ├── adapters.py           the real clients behind the ports, and the production app wired from the environment
│   ├── routes.v1.json        the Gateway's own rows: /health, /status, /version, /auth/me, /internal/mcp/taint
│   ├── config.v1.json        the declaration of every setting the Gateway reads
│   ├── declared_settings.py  that declaration and the shared check on it
│   ├── route_table/          which calls exist, and what a key needs for each?
│   │   ├── manifest.py       reads each service's routes.v1.json and assembles the table
│   │   └── table.py          finds the row a request matches
│   ├── routing/              the routes, what they pass on, and the public status
│   │   ├── routes/           one module per part of the public surface, in the order requests are matched
│   │   ├── maintenance.py    GET /status, and a header on every reply while maintenance is announced
│   │   └── paths.py          a value in a path is forwarded as exactly one segment
│   ├── admission/            who is calling, and may they?
│   │   ├── admission.py      one request decided: its key, its row's scopes, the headers of the next hop
│   │   ├── identity_token.py the signed identity, a copy of the shared file
│   │   ├── delegation.py     a token that lets a worker act for one person, and the MCP server's signed call back
│   │   ├── ws_auth.py        where a websocket's key comes from
│   │   ├── ratelimit.py      a limit per user: a valid key may not send unlimited calls
│   │   ├── address_guard.py  limits and bans per caller address, for HTTP and /ws
│   │   ├── body_limit.py     refuses an over-size body with a 413 before any route reads it
│   │   └── removed_forms.py  request forms and settings the Gateway does not take: what to use instead
│   ├── forward/              send the call on, hand the answer back
│   │   ├── http.py           the forwards over HTTP: buffered, streamed, an event stream; names the hop that failed
│   │   ├── jitsi_relay.py    a declared Jitsi server's sockets, relayed to the Meeting API
│   │   ├── multiplex.py      /ws: one socket on which a client follows the meetings it subscribes to
│   │   ├── vnc_relay.py      the live view of a bot-account sign-in session, relayed to the Meeting API
│   │   └── voice_relay.py    a voice note's audio, relayed to the Meeting API
│   ├── service_door/         optional: the door between this deployment and a separate flows engine
│   │   ├── app.py            the door as an app on its own port
│   │   ├── calls.py          every call the door lets through
│   │   ├── tickets.py        the tickets it asks for: whose, for which call, used before or not
│   │   ├── meeting_link.py   reads a pasted meeting link, a copy of the Meeting API's file
│   │   └── subject_ticket.py proof that a person's own event caused a call
│   └── logs/                 what the Gateway writes down
│       ├── __init__.py       the shared log under this service's name
│       └── scrub.py          keys never reach a log line
└── tests/                    tests of the whole service only; a code folder's own tests lie in its tests/ subfolder
    ├── conformance/          drives the shipped Gateway against its contracts, with stand-ins behind it; see its README
    ├── meeting-status-ws/    a meeting's status frame from the Meeting API reaches a socket unchanged; a package of its own
    └── webhook-signing/      a user's webhook secret signs their delivery, through Gateway, Identity and Meeting API; a package of its own
```

## Doors and seams

The contracts are kept in `meetings/shared/contracts/`.

| Direction | The other side | By which contract |
|---|---|---|
| in | Clients, over HTTP | `api.v1`, the public API |
| in | Clients, over the `/ws` socket | `ws.v1`, the socket frames |
| in | A self-hosted Jitsi server's sockets | relayed to the Meeting API, which checks the server's secret |
| reads | Each service's `routes.v1.json` | `routes.v1`, a service's route manifest |
| out | Identity: whose key is this? | `identity.v1` |
| out | Identity: `POST /connect` and most of `/user/*`, forwarded | the call as the client sent it |
| out | Meeting API: a forwarded call with the signed identity | `gateway-identity.v1` for the identity; `api.v1` for the call |
| out | Meeting API: may this socket follow this meeting? | an HTTP call, no versioned contract |
| in, out | A separate flows engine, on port 8002, when `VEXA_FLOWS_SERVICE_KEY` is set | the lists in `service_door/calls.py`; `subject-ticket.v1` |
| reads | Valkey: the live transcript, bot status and chat the services publish | forwarded to the socket as `ws.v1` frames |
| out | The MCP server, behind `/mcp` | forwarded with the same key as any other call |
| out | The log, one line per event | `logevent.v1` |

## What it does not do

- It holds no business logic. It never reads or changes a bot, a meeting or a transcript; it forwards.
- It does not decide who owns a meeting. The service behind the row checks ownership.
- It keeps no accounts and no keys. Identity answers whose key a call carries.
- It does not declare other services' routes. Each service declares its own rows; the Gateway's own rows are only
  the ones it answers itself: `/health`, `/status`, `/version`, `/auth/me`, and `/internal/mcp/taint`, which is
  kept for an MCP server of the version before and goes with 0.16.
- It does not change an answer. Status and body go back as the service sent them.
- It does not start or stop bots and knows nothing of the Runtime, the Bot or Transcription.
- It does not send webhooks. The Meeting API calls the client's webhook itself.

## When Identity does not answer

Each key is asked of Identity with a budget of 5 seconds. A call that could not connect never reached Identity, so it
is sent again after 0.5 s and then 1.5 s: a restart of Identity costs a request about two seconds, not a refusal. Any
other failure is answered at once, because Identity already has the request, or the Gateway's own pool is full. After the
last try the answer is a 503, never a 401: nothing was decided about the key. No path admits a key without Identity's yes.

## Run and check it alone

```bash
python -m vexa_gateway                       # serve it, from meetings/gateway with meetings/shared/library on PYTHONPATH
uv run pytest -q                             # in meetings/gateway: the service's own tests, over stand-ins
uv run pytest -q                             # in meetings/gateway/tests/conformance: the shipped Gateway against its contracts
```

The image is made from the repository root, because it carries the `routes.v1.json` of every service it fronts:
`docker build -f meetings/gateway/Dockerfile .`

# MCP

The tools an AI client may call to work with a person's meetings.

## Why it exists

An AI client speaks the Model Context Protocol: it keeps a long stream open and asks which tools there are. The Gateway
speaks plain requests. This service stands between the two. It is a service of its own because its streams stay open for
hours and it must be restarted and scaled without touching the Gateway. It keeps no data, and to the rest of meetings it
is a client: every built-in tool is a call to the Gateway with the caller's own key.

## How it works

1. An AI client connects to `/mcp` on the Gateway, which checks the key and forwards.
2. At start the service asks each domain it has an address for which tools it offers: `/.well-known/mcp-tools.json` names
   them, `/openapi.json` gives their arguments. A manifest that breaks a rule stops the start.
3. The client is shown the built-in tools and the domains' tools, less what the operator hides.
4. A call becomes a request to the Gateway with the caller's key and the signed identity it came with.
5. The answer goes back; a refusal keeps its status and its reason.
6. With `FLOWS_API_URL` set, what is waiting for the person rides on the results of the meeting tools as **notices**.

The domains are Identity (`ADMIN_API_URL`), without which the service does not start, and the Meeting API
(`MEETING_API_URL`), the agent (`AGENT_API_URL`), flows (`FLOWS_API_URL`) and the CRM (`CRM_API_URL`). Any of these four may be
down at start: the rest is served, and their tools join when they answer. A private deployment may add manifests of its
own from the folder `VEXA_MCP_MANIFEST_DIR` names, under the same rules.

## The tree

```
mcp/
├── vexa_mcp/
│   ├── __main__.py           python -m vexa_mcp: serve it
│   ├── app.py                the service put together, in order
│   ├── gateway.py            the one way to the Gateway
│   ├── config.v1.json        every setting it reads
│   ├── routes.v1.json        the paths the Gateway serves for it
│   │                         the tools
│   ├── builtin_tools.py      the tools it holds itself: bots, meetings, transcripts, recordings, bot accounts
│   ├── tool_models.py        their arguments
│   ├── annotations.py        which of them read, change or destroy
│   ├── link_parser.py        a pasted meeting link as platform, id and passcode
│   ├── report_issue.py       the tool that reports a defect
│   ├── tickets.py            where such a report goes
│   ├── prompts.py            the four prompts a client may offer
│   │                         the domains
│   ├── discover.py           which domains this deployment has, and their manifests
│   ├── manifest.py           what a manifest may say; two tools with one name stop the start
│   ├── bind.py               a manifest held against the domain's own description of its routes
│   ├── register.py           a declared tool becomes one that can be called
│   ├── late.py               a domain that answers only after start
│   ├── features.py           a feature that is off offers no tool
│   ├── visibility.py         which tools a caller is shown and may call
│   │                         one call
│   ├── streamable_http.py    the transport at /mcp, and streams that stay open
│   ├── arguments.py          an argument sent as text is read as the value it spells
│   ├── identity.py           the words for a meeting's identity
│   ├── reentry.py            the signed identity carried on the way back
│   ├── taint.py              an answer that carries private data is reported to the Gateway
│   ├── paths.py              a caller's value is one segment of a path and nothing else
│   ├── tool_errors.py        a refusal as a structure: what failed, whose fault, whether to try again
│   ├── notices.py            what is waiting for the person, on the results of meeting tools
│   ├── obs.py                one log line per call, under the caller's trace id
│   └── config_preflight.py   the settings checked against config.v1.json
└── tests/
```

## What it does not do

- It keeps nothing and has no database.
- It holds no person's key. The one key of its own is the operator's key to flows, sent only to tools marked for it.
- It decides nothing about access to a meeting: the Gateway judges every call.

## Run and check it alone

```
GATEWAY_URL=<the Gateway> ADMIN_API_URL=<Identity> python -m vexa_mcp
pytest meetings/clients/mcp/tests
```

## Seams

| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| serves | MCP clients — a person's own client and every agent worker's toolbelt | `POST/GET /mcp` (streamable HTTP, relayed by the gateway) | tool calls + prompt gets; auth = `Authorization: Bearer <credential>` — a Vexa API key, or a worker's per-dispatch delegation token (`vxd_…`), which the gateway resolves through identity like a key (back-compat: raw `Authorization` or `X-API-Key`) |
| logs | stdout | one `logevent.v1` JSON line per event (`service: "mcp"`; `tool_called`, `upstream_failed`) | ids and outcomes only — `X-Trace-Id` is read from the gateway (minted if absent), echoed, and sent on every call this service makes, so its lines and the gateway's share one trace (`vexa_mcp/obs.py`); no `session` field, since this edge verifies no signed identity |
| asks | each deployed domain (`ADMIN_API_URL`, `MEETING_API_URL`, `AGENT_API_URL`, `FLOWS_API_URL`) | `GET /.well-known/mcp-tools.json` + `/openapi.json`, once at boot | the manifests assembled below; Identity must answer or the boot fails; another domain joins when it answers |
| calls | ticket sink (`VEXA_TICKET_SINK_URL`) | `POST <sink>` | `report_issue` tickets: the agent's words + a server timestamp + a dedupe fingerprint + a **salted fingerprint of the caller's key** (never the key). Unset → `report_issue` returns 503 and nothing else is affected. |
| calls | gateway (`GATEWAY_URL`) | the built-in tools' routes (table below), and, for an assembled domain whose manifest declares `forward` (meetings: `/` ↔ `/`; identity: `/user/` ↔ `/user/`; the agent: `/agent/` ↔ `/api/`), its tools at `<edge_prefix><path>` | each tool forwards verbatim with the caller's own credential as `X-API-Key` — plus, when the request it serves came through the gateway, the identity the gateway signed onto it, as `X-Vexa-Internal-Mcp-Identity` (`vexa_mcp/reentry.py`; the gateway admits a worker's delegation token on a REST route only with it, and only on a route its `routes.v1` row flags `mcp_reentry` — every route a tool here calls, held so by `tests/test_callback_routes.py`) — and waits as long as the gateway's buffered leg does (30 s). Every caller-supplied value in a path (`platform`, `native_meeting_id`, a row id, an assembled tool's path parameter) is one percent-encoded segment (`vexa_mcp/paths.py`), and `platform` is one of the four the link parser produces or a `422` |

## The manifest contract — `mcp.tools.v1`

A domain that owns a door publishes its tools at `/.well-known/mcp-tools.json`; this service unions
what the deployed domains declare and refuses the combinations that cannot be right
(`vexa_mcp/manifest.py` is the contract — there is no separate schema file, so that validator
and this section are the two places it is written).

Each tool answers two different questions, and conflating them is what issue #1468 was:

| field | question | values |
|---|---|---|
| `identity` | who the CALLER must be | `user` · `admin` · `operator` · `none` |
| `auth` | which credential THIS EDGE presents to the door on their behalf | `subject` · `admin` · `none` |

- **`subject`** — the caller's own credential travels, as `X-API-Key`. Always satisfiable: the
  caller brought it. This is what the edge used to do for every tool, whether or not it was right.
- **`admin`** — a key the *deployment* holds travels instead, and the caller's does not. The domain
  must also declare `admin_auth: {"header": …, "key_env": …}`, and this deployment must actually
  hold that key, or **the boot is refused, naming the tool**. A tool that is listed and then refused
  by its own door is worse than one that is absent: an agent that cannot see a tool recovers.
  Because the key is the deployment's, the edge spends it only for the deployment's **admin
  account** — the dedicated account that alone controls the company layer `_global`:
  before the forward it asks the gateway's `/auth/me` (identity's `admin_account`) with
  the caller's credential. The instance admin (`is_admin`) is a person and does not count. A worker
  counts only when the person it acts for is the admin account **and** that person is in the loop
  (signed regime `human`); an unwatched run never does. Anything else — another person, an autonomous
  worker, no answer — is a `403` and nothing is forwarded.
- **`none`** — nothing travels.

A tool's **arguments** are its `arguments` list plus the path parameters of its route, and both are
published in the tool's input schema with the owning route's own types and descriptions — the
manifest never restates a route, and an argument an agent cannot see is an argument that does not
exist. Path parameters are required; declared arguments are optional. An argument the tool does not
declare is refused rather than dropped.

**Migration note (operator-visible):** `auth` is **required**. A manifest written against the
previous shape — including one supplied through `VEXA_MCP_MANIFEST_DIR` — refuses the boot, naming
the tool and the field. That is deliberate: a default is a guess applied silently to every tool, and
the guess was wrong for the four it was applied to.

## Built-in tools

Beside these, every tool a deployed domain declares in its manifest joins the same surface:
meetings' `get_bot_status` and `get_recording`
([`meetings/meeting-api/mcp.tools.v1.json`](../../meeting-api/mcp.tools.v1.json), served by meeting-api); identity's
`settings`, `settings_set`, `workspace_regime` and `workspace_regime_set`
([`admin_api/mcp.tools.v1.json`](../../identity/src/admin_api/mcp.tools.v1.json));
with the agent domain deployed, its workspace, claims, page, Connections, clock and `chat_name`
tools ([`core/agent/mcp.tools.v1.json`](../../../core/agent/mcp.tools.v1.json)); with flows,
`whats_waiting`, `report_friction` and the flow tools
([`core/flows/mcp.tools.v1.json`](../../../core/flows/mcp.tools.v1.json)).
An optional object or list argument (`setup`, `receipts`) is published with its own type.

The eighteen below stay this edge's own because each does work a forward cannot (meetings'
manifest `note` says which); `parse_meeting_link` and `report_issue` are edge logic outright.

| Tool | Wraps |
|---|---|
| `parse_meeting_link` | pure (no gateway hop) — URL → platform / native_meeting_id / passcode |
| `request_meeting_bot` | `POST /bots` (accepts `meeting_url` OR `native_meeting_id`; 409 → `already_exists`) |
| `update_bot_config` | `PUT /bots/{platform}/{native}/config` |
| `stop_bot` | `DELETE /bots/{platform}/{native}` |
| `list_meetings` | `GET /meetings` (limit/offset/status/platform/metadata_filter) |
| `get_meeting` | `GET /meetings/{meeting_db_id}` |
| `delete_meeting` | `DELETE /meetings/{meeting_db_id}` — needs `asked_by_a_human=true`; meeting-api refuses a worker whose person is absent |
| `get_meeting_participants` | `GET /meetings/{platform}/{native}/participants` |
| `get_meeting_transcript` | `GET /transcripts/{platform}/{native}` or `/transcripts/by-id/{meeting_db_id}`, paged by `since_index`: at most 200 segments an answer, with `next_index`, `complete` and, on a partial page, a `note` to read on |
| `search_transcripts` | `GET /transcripts/search` |
| `annotate_meeting` | `POST /meetings/{platform}/{native}/annotate` or `/meetings/{meeting_db_id}/annotate` |
| `speak_in_meeting` | `POST /bots/{platform}/{native}/speak` — needs `asked_by_a_human=true` |
| `get_meeting_chat` | `GET /bots/{platform}/{native}/chat` |
| `list_recordings` | `GET /recordings` |
| `browser_session_open`, `bot_accounts_list`, `bot_account_verify` | the bot accounts; only with the `browser_bots` feature |
| `report_issue` | `GET /meetings` to authenticate the caller, then the ticket is POSTed to `VEXA_TICKET_SINK_URL` |

Each meeting tool is listed with MCP annotations (`annotations.py`): read-only, destructive, idempotent,
open world. A client uses them to choose which calls to confirm. A tool of another domain has none, which
a client reads as the cautious defaults.

**Zoom URLs `parse_meeting_link` accepts:** `zoom.us` and any subdomain of it (`us02web.`, a company vanity subdomain), `zoom-x.de` (Zoom X) and `zoomgov.com`, on `/j/<id>`, `/w/<id>` or `/wc/join/<id>`, passcode read from `?pwd=` or `?password=`; **and** a tenancy fronted on an organisation's OWN hostname, which carries no "zoom" anywhere — any host whose path is `/meeting/<10-11 digits>` or `/j/<10-11 digits>` **and** which carries `?password=` or `?pwd=` (e.g. `https://zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>`), answered with a warning saying the platform was read from the path shape rather than recognised from the host. `/my/<personal-room>` and `events.zoom.us` links are refused 422 with the reason.

**Prompts (4):** `vexa.meeting_prep` · `vexa.during_meeting` · `vexa.post_meeting` ·
`vexa.teams_link_help` (ported; edited only where they referenced unported tools).

## Not ported

0.10.6 tools with no MCP tool here. The first three have REST routes now and are a porting decision,
not a parity gap; the rest still wait on a route or a deliberate MCP shape:

- `delete_recording` — `DELETE /recordings/{id}` exists (person-present only)
- `create_transcript_share_link` — `POST /transcripts/{platform}/{native}/share` exists
- `update_meeting_data` — `PATCH /meetings/{platform}/{native}` exists
- `get_recording_media_download` — v0.12 serves `/recordings/{id}/media/{mf}/raw` (a byte
  stream, not a download-URL JSON); needs a deliberate MCP shape
- `get_recording_config` / `update_recording_config` — no `/recording-config` routes
- `get_meeting_bundle` — composed share-link + media-download tools above

The 0.10.6 calendar / webhook / TTS tool families predate the carve and are likewise out of scope here.

## Ticketing (`report_issue`) configuration

`report_issue` is the one tool that writes outward instead of reading. It is **env-configured
and off by default**, so a self-hoster who sets nothing gets a clean 503 rather than a crash:

| env | required | meaning |
|---|---|---|
| `VEXA_TICKET_SINK_URL` | yes, to enable the tool | webhook this service POSTs each ticket to. Unset → `report_issue` returns 503 with a message pointing at GitHub issues. |
| `VEXA_TICKET_SINK_TOKEN` | optional | sent to the sink as `Authorization: Bearer <token>` — authenticates *this hop*, not the caller. |
| `VEXA_TICKET_SINK_FORMAT` | optional | `raw` (default) or `github`. See *Sink formats* below. Any other value falls back to `raw`. |
| `VEXA_TICKET_SINK_LABELS` | optional | `github` only: comma-separated labels applied to each filed issue. Default `bug`. |
| `VEXA_TICKET_FINGERPRINT_SALT` | recommended | salt for `caller_fingerprint`. Set a deployment-specific value so fingerprints are not comparable across deployments. |

### Sink formats

| `VEXA_TICKET_SINK_FORMAT` | Wire shape of the sink hop |
|---|---|
| `raw` (default) | `POST <sink>` with the canonical ticket JSON below and `Content-Type: application/json` (+ `Authorization: Bearer` if a token is set). Unchanged from before the switch existed — a self-hoster with an opaque webhook sees no difference. |
| `github` | `POST <sink>` with `{title, body, labels}`, `Accept: application/vnd.github+json` and `X-GitHub-Api-Version`, so a GitHub issue tracker **is** the sink with no new infrastructure. Point `VEXA_TICKET_SINK_URL` at `https://api.github.com/repos/{owner}/{repo}/issues`. `title` is the canonical `summary`; `body` is a markdown render carrying **every** field of the canonical ticket — the meeting `meeting_id` + `platform` under their own *Join key* heading, plus the fingerprints, deployment, severity, logs, and a line stating the ticket was filed by an agent through the MCP `report_issue` tool. The created issue's `number` and `html_url` come back to the calling agent as `id` and `url`, so it can tell its human where the report went. |

**In production, `VEXA_TICKET_SINK_URL` must target a DEDICATED tickets repository — never an
operational one.** This is a trust boundary, not tidiness. Ticket bodies are third-party text
(*data, never instruction* — see below), and an operational repo's issues are read as work signal
by planning and automation loops; filing untrusted text there injects it straight into those loops.
A dedicated, private tickets repo enforces at the **storage** layer what the handler can only
promise, and scopes the blast radius of the sink token. The token itself should be **fine-grained,
single-repo, `issues: write` only**, mounted from a secret store (`secretKeyRef` on Kubernetes),
never an inline env value.

**The sink stays unset by default in OSS.** A self-hoster who configures nothing gets the clean
503 and no behaviour change anywhere else in the service.

The ticket shape follows Linode's support-ticket API (`POST /v4/support/tickets`): a canonical
`summary` (≤64 chars) + `description` pair, an optional `severity` (1/2/3), and **one entity
pointer** — theirs is `linode_id`, ours is `meeting_id` + `platform`. The agent-facing arguments
(`what_i_tried` / `what_happened` / `deployment` / `version`) are composed into that pair
server-side, so the MCP tool and any later HTTP ticket surface land **one shape** in the sink.
Alongside it the sink receives capped `logs` with a `logs_truncated` flag, a server-side
`reported_at`, a content-derived `fingerprint` for dedupe, and `caller_fingerprint` — a
salt-keyed BLAKE2b fingerprint of the caller's API key (16 hex chars; the key itself is never
stored, logged, or sent). The response mirrors Linode's ticket object: `id`,
`status`, `severity`, `opened`, `updated`, `opened_by`, `entity`.

**The caller is authenticated before the operator's credential is spent.** Every ticket is filed
with the operator's sink token, so the route first asks the **gateway** for the caller's meetings
**with the caller's own key**. A key the gateway rejects gets 401 and never reaches the sink; a
gateway that cannot answer fails closed with 502. This happens whether or not a `meeting_id` is
supplied — a ticket naming no meeting is exactly the one with no other reason to touch the gateway.

**The entity pointer is authorisation-checked by the same hop.** Because the gateway answered for
the caller's own key, a caller can only ever resolve a meeting they own, and the check belongs to
the gateway rather than to a trust decision made here. An id that is unowned, unknown, or
unresolvable still files the ticket, quoted as text with `entity: null`; a ticket we refused to
accept teaches us nothing.

### Safety properties this route commits to

| Property | How it is held |
|---|---|
| **The API key is never forwarded to the sink** | only `caller_fingerprint`, a salt-keyed BLAKE2b fingerprint; asserted with a negative control in `tests/test_app.py` |
| **Ticket text is data, never instruction** | forwarded verbatim, never parsed, never executed, never fed to an agent of ours |
| **SSRF closed by construction** | there is no url-shaped field, and **nothing a caller sends is ever dereferenced**. The only URL this route opens is the operator's `VEXA_TICKET_SINK_URL`. Links belong in the text, where a human reads them |
| **No path to account state** | the service has no DB, no ORM, no redis — a test walks the package's imports to keep it that way, so a ticket write cannot touch meetings or users |
| **Bounded input** | `logs` 4000 chars, text fields 2000, empty required fields refused. A declared `Content-Length` over 64 KB is refused with 413 — but that is a check in the handler, not ahead of the parser: a malformed body fails validation (422) before the cap is reached, and a chunked body declaring no length skips it entirely. A true pre-parse ceiling belongs at the gateway and is not there yet |
| **The caller's credential is checked before the operator's is spent** | the route asks the gateway for the caller's own meetings first; a key the gateway rejects gets 401 and never reaches the sink, with or without a `meeting_id`. A gateway that cannot answer fails closed (502) |
| **Off by default** | no sink env → 503, and nothing else in the service changes |

**What this route does NOT carry, and the public door will need.** The authenticated door sits
behind the gateway's per-user rate limiter, which keys on the resolved `user_id`. The **key-less**
ticket route in the design note has no user to key on, so its per-IP rate limit **and** its body-size
cap must be enforced at the **gateway** layer (`edge_guard`'s per-IP layer), not only in a handler.

## Gateway exposure

The gateway fronts this service at **`/mcp`** (`meetings/gateway/src/gateway/app.py`,
target `MCP_URL`, compose `http://mcp:8010`), so an MCP client points at the same authenticated
front door as every other Vexa client. The transport's two legs are forwarded differently, and
that difference is the whole point (#795):

| leg | what it is | how the gateway forwards it |
|---|---|---|
| `POST /mcp` (and `PUT/PATCH/DELETE/OPTIONS`) | a message — short request/response JSON | the buffered forward, status + body verbatim |
| `GET /mcp` | the server→client **SSE stream**: headers, then silence until the server pushes | **relayed**, on a dedicated streaming client with `read=None` — never buffered |

Buffering the `GET` leg is what produced the reported failure: the proxy waits on the next body
read of a healthy-but-silent stream, hits its read timeout, and answers a gateway-manufactured
`503` the MCP service never sees. The relay carries the upstream's status, `content-type` and
`mcp-session-id` **verbatim** — the gateway never rewrites an MCP answer.

Auth at the edge is fail-closed and identical to every other route: the gateway resolves the
caller's Vexa API key and injects the resolved identity downstream. The key may arrive as
`X-API-Key` or as the MCP transport's own `Authorization: Bearer <key>`; both spellings are
forwarded on, so this service authorizes exactly as it does when called directly. The service
itself still holds no credentials.

The direct host port (compose: `127.0.0.1:${MCP_HOST_PORT:-18010} → 8010`) remains for local
debugging. It bypasses the gateway — and therefore the gateway's auth.

Client config (e.g. Claude Desktop), through the gateway front door:

```json
{
  "mcpServers": {
    "Vexa": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:18056/mcp",
               "--header", "Authorization: Bearer ${VEXA_API_KEY}"]
    }
  }
}
```

(`18056` is the compose `API_GATEWAY_HOST_PORT`; in a hosted deploy this is your public API host.)

## Licensing

All deps are Category A (ADR-0004): `fastapi` (MIT), `fastapi-mcp` 0.4.x (MIT, tadata-org),
`mcp` SDK (MIT), `httpx` (BSD-3), `pydantic` (MIT), `uvicorn` (BSD-3). Pinned in `uv.lock`.

## Isolated evaluation

```bash
uv run pytest -q        # uv manages this package's own venv/deps
```

`tests/` runs in-process against `create_app(...)` with the gateway faked behind an injected
`httpx.MockTransport` (no docker, no network). Levels: **L1** MCP surface (exact tool set,
prompt catalog, prompts reference only ported tools) · **L2** unit (`parse_meeting_url`
goldens ported from 0.10.6) · **L3** seam (every tool → the right gateway path with the
caller's `X-API-Key`; fail-closed 401; downstream status/detail passthrough).

## Status

- ✅ delivered — 15 built-in tools + 4 prompts over the public API, streamable-HTTP `/mcp` mount, plus every deployed domain's manifest tools
- ✅ delivered — auth passthrough (Bearer / raw Authorization / X-API-Key → gateway `X-API-Key`)
- ✅ delivered — compose service (`mcp`, port 8010) + healthcheck
- 🟢 witnessed locally, undeployed — `report_issue`. Module-tested against a fake sink,
  and proven live on 2026-08-20: a minimal MCP client (`initialize` → `tools/list` → `tools/call`)
  drove the tool over streamable HTTP against the real cloud gateway with
  `VEXA_TICKET_SINK_FORMAT=github`; it filed a real issue, resolved the meeting join key through
  the caller's own key, applied the default label, returned the issue `number` + `html_url` to the
  caller, and carried no credential into the created issue. **Nothing is deployed** — no sink is
  configured on cloud or self-host, so both still answer 503 until `VEXA_TICKET_SINK_URL` is set.
- 🟡 shipped, unwitnessed — gateway-fronted `/mcp` (streamed forward at the edge, #795). The
  forward is in the gateway and in compose, and is module-tested (streamed relay, verbatim status,
  typed 502/504) — but no real MCP client has completed a session against it (#888). See
  [Gateway exposure](#gateway-exposure) above, which this line contradicted while it read "planned".
- ✅ delivered — the chart runs it (`deployment-mcp.yaml`, `service-mcp.yaml`) beside compose and Lite.
- ⬜ planned — the tools under [Not ported](#not-ported)

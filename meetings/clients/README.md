# meetings/clients

The clients of meetings: what a person, a program or an AI agent uses to reach the product from outside.

## Why it exists

The product itself only answers calls at one door, the Gateway. Without this folder a person would have no page to
open, a meeting tab would have nothing to capture it, a program would have to write its own calls, and an AI agent
would have no tools. Each client holds no data of its own and reaches the product through the Gateway, as any
outside caller does; the Dashboard has one exception, named below.

## How it works

1. A person in a browser opens the **Dashboard**. One page records a room with the device's microphone. Its pages call the dashboard's own `/api/*` routes; those keep the
   person's token in a cookie and forward each call to the Gateway. Live updates come over the Gateway's `/ws` socket.
2. A person in a meeting tab opens the **Extension**. It captures the audio of that tab and shows the live transcript
   in its side panel. It asks the Gateway for the list of bots with the person's API key and listens on `/ws`.
3. Your code uses the **Python** client. It knows only the Gateway's address and an API key, and sends every call
   there with the key in the `X-API-Key` header.
4. An AI agent connects its MCP client to `/mcp` on the Gateway, with the same key as any other caller. The Gateway
   relays it to the **MCP** server. Each tool the agent calls becomes a call back to the Gateway, with the caller's
   own key.
5. The Dashboard and the Extension both show live transcripts. They share one library, **Transcript-rendering**,
   which merges, orders, de-duplicates and groups the live segments by speaker. It makes no calls itself.

## The tree

```
meetings/clients/
├── README.md                 this page
├── dashboard/                the web pages: send a bot, record a room with a microphone, read live and past transcripts and recordings, manage keys and the webhook
│   ├── README.md             the dashboard's own page: its sessions, its tree
│   ├── .env.example          every setting the server side reads
│   ├── next.config.ts        base path and the rewrite of /ws to the Gateway
│   ├── Dockerfile, docker-entrypoint.sh, Makefile     the image and how it is made
│   ├── scripts/              write and check the release label the pages show
│   ├── src/                  proxy.ts (the session check before every request), app, components, hooks, stores, lib, types
│   └── tests/                its tests
├── extension/                the browser extension: captures the meeting tab a person is already in, shows the live transcript
│   └── build.mjs, src/, scripts/, fixtures and tests beside the code
├── python/                   a small Python client that reaches the product through the Gateway only
│   └── vexa_slim/, tests/
├── claude-plugin/            the Claude Code plugin: points Claude at the MCP server, with two skills
│   ├── README.md             how to install it
│   ├── .claude-plugin/plugin.json     its name, its settings and the MCP address
│   └── skills/               meetings, setup
├── mcp/                      the MCP server: the meetings tools an AI agent may call
│   ├── README.md             how it works, its domains, its full tree
│   ├── vexa_mcp/             the service: built-in tools, each domain's declared tools, the /mcp transport, notices
│   └── tests/                one file per rule
└── transcript-rendering/     the library the dashboard and the extension share: ordering, de-duplication, speaker grouping
    └── src/, and its built dist/, committed so that a consumer needs no build
```

Only the dashboard and the MCP server are drawn in detail.

## Doors and seams

| Direction | The other side | By which contract |
|---|---|---|
| in | a person's browser → Dashboard | the dashboard's own pages and `/api/*` routes |
| in | a person's meeting tab → Extension | the tab's audio, captured in the browser |
| in | your code → Python | the client's functions and its command line |
| in | an AI agent's MCP client → Gateway `/mcp` → MCP | MCP over streamable HTTP; the tools each domain declares in its `mcp.tools.v1` manifest |
| out | Dashboard, Extension, Python, MCP → Gateway | `api.v1`, the public API |
| out | Dashboard, Extension → Gateway `/ws` | `ws.v1`, the socket frames |
| out | Dashboard → Gateway `/voice-notes/<id>/stream` | `capture.v1`, the sound of a room from the microphone |
| out | Extension → [Desktop](../desktop/README.md), on the same machine | `capture.v1`, the captured audio and events; `recording.v1` |
| inside | Dashboard, Extension → Transcript-rendering | the library's exports |

`api.v1` and `ws.v1` are listed in [`meetings/shared/contracts/`](../shared/contracts/README.md).

## What it does not do

- It keeps no data. No client has a database; what a client shows, it asked the Gateway for.
- It reaches no service behind the Gateway directly: not the Meeting API, not the Bot. The Dashboard alone calls Identity,
  with the operator's key, and an agent service where one runs. MCP asks each domain at
  start which tools it offers; the tools themselves go through the Gateway.
- It is imported by nothing. No other folder under `meetings/`, and nothing under `brain/`, imports a client. The evaluation viewer in
  `meetings/shared/checks/eval/mixed-ui` alone serves the built Transcript-rendering.
- It is not the brain's page. The brain draws its own page from its packages, behind its own door, Edge.

## Run and check it alone

There is no single command for the folder; each client runs alone:

| Client | Run | Check |
|---|---|---|
| Dashboard | `npm run dev` | `npm test` |
| Extension | `node build.mjs`, then load `dist/` in Chrome | `npm test` |
| Python | `python -m vexa_slim models` | `pytest` |
| MCP | `python -m vexa_mcp` | `pytest` |
| Transcript-rendering | `npm run build` | `npm test` |

The dashboard, the extension and Transcript-rendering stand outside the pnpm workspace, each with its own npm lock. The
dashboard's `.gateignore` takes it out of the per-directory gates (ADR-0007).

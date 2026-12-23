# meetings/clients — what stands in front of the meeting services

Each client reaches the services only through the gateway and its published contracts (`api.v1`, `ws.v1`).

| Client | What |
|---|---|
| [`extension/`](extension/) | the browser extension: captures a tab and shows the live transcript |
| [`python/`](python/) | the Python client and command line |
| [`mcp/`](mcp/) | the MCP server: the domains' tools as one surface |
| [`dashboard/`](dashboard/) | the web client every deployment ships |
| [`transcript-rendering/`](transcript-rendering/) | the published library that orders and groups live transcript segments |

## Libraries published on their own

Packages outside the pnpm workspace, each with its own lock file and its built `dist` committed, so a
consumer needs no workspace build step. They pass the per-directory gates like the rest of the tree.

- **[`transcript-rendering/`](transcript-rendering/)** — `@vexaai/transcript-rendering`: deduplication,
  ordering and speaker grouping of live transcript segments. Used by:
  - `meetings/clients/extension` — the side panel bundles its source (`build.mjs` alias);
  - `meetings/clients/dashboard` — `file:../transcript-rendering`, from `dist`;
  - `meetings/shared/checks/eval/mixed-ui` — the evaluation viewer serves `dist/index.js`.

## The dashboard

- **`dashboard/`** — the web client: sign-in, bots, live and past transcripts, recordings, API keys,
  webhooks, calendar. It is outside the pnpm workspace and installs from its own npm lock. Its
  `.gateignore` takes it out of the per-directory gates (ADR-0007).

# meetings/clients — what stands in front of the meeting services

Each client reaches the services only through the gateway and its published contracts (`api.v1`, `ws.v1`).

| Client | What |
|---|---|
| [`extension/`](extension/) | the browser extension: captures a tab and shows the live transcript |
| [`python/`](python/) | the Python client and command line |
| [`mcp/`](mcp/) | the MCP server: the domains' tools as one surface |
| [`dashboard/`](dashboard/) | the hosted dashboard, deprecated |
| [`transcript-rendering/`](transcript-rendering/) | the published library that orders and groups live transcript segments |

## Libraries published on their own

Packages outside the pnpm workspace, each with its own lock file and its built `dist` committed, so a
consumer needs no workspace build step. They pass the per-directory gates like the rest of the tree.

- **[`transcript-rendering/`](transcript-rendering/)** — `@vexaai/transcript-rendering`: deduplication,
  ordering and speaker grouping of live transcript segments. Used by:
  - `meetings/clients/extension` — the side panel bundles its source (`build.mjs` alias);
  - `meetings/clients/dashboard` (deprecated) — `file:../transcript-rendering`, from `dist`;
  - `meetings/shared/checks/eval/mixed-ui` — the evaluation viewer serves `dist/index.js`.

## The dashboard

- **`dashboard/`** — the hosted dashboard as it runs at dashboard.vexa.ai. **Deprecated**: kept for existing
  users, no new features ([`RETIRING.md`](dashboard/RETIRING.md)). It is outside the pnpm workspace, and its own
  `.gateignore` takes that tree, and only that tree, out of the per-dir gates (ADR-0007). Nothing in
  the product builds or references it.

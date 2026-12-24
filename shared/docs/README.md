# docs/ — where each kind of documentation lives

**The law is published.** The constitutions, protocols, and compliance maps are single-sourced
in [`shared/docs/docs/`](docs/) — the Mintlify site (docs.vexa.ai), nav group **Governance** — and
served to agents as `.md` + `/llms.txt` automatically. Start at
[`shared/docs/docs/governance/index.mdx`](docs/governance/index.mdx) ("How Vexa is run").

What remains here, deliberately repo-side:

- [`adr/`](adr/) — the case law: decision records the governance pages cite.
- [`views/`](views/) — **generated** architecture projections (`architecture.dsl`, `.mmd`) —
  written by `pnpm arch:dsl` / `arch:viz`, drift-checked by `gate:dataflow`. Never hand-edit.
- [`capabilities.json`](capabilities.json) — the list of what the product can do, each with its setting, status, code,
  test and page; a check holds it to the tree.
- [`test-scenarios/`](test-scenarios/) — internal manual test notes.
- `ARCHITECTURE.md`, `DELIVERY*.md`, … — **pointer stubs** kept so historical links (issues,
  PRs, Discord) resolve; the content lives in `shared/docs/docs/governance/`.

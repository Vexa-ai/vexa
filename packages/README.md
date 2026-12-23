# packages — libraries published on their own

Packages outside the pnpm workspace, each with its own lock file and its built `dist` committed, so a
consumer needs no workspace build step. They pass the per-directory gates like the rest of the tree.

- **[`transcript-rendering/`](transcript-rendering/)** — `@vexaai/transcript-rendering`: deduplication,
  ordering and speaker grouping of live transcript segments. Used by:
  - `clients/extension` — the side panel bundles its source (`build.mjs` alias);
  - `services/dashboard` (deprecated) — `file:../../packages/transcript-rendering`, from `dist`;
  - `core/meetings/eval/mixed-ui` — the evaluation viewer serves `dist/index.js`.

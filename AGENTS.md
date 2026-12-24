# AGENTS.md — for coding agents in this repository

Read [CONTRIBUTING.md](.github/CONTRIBUTING.md) first: it is short and holds for you as for anyone. This page
adds what an agent needs.

- **[Architecture](shared/docs/docs/governance/architecture.mdx)** — the code guide: how the tree is laid out,
  where things go, and the rules (P1–P24). Your change must fit them.
- **[Delivery](shared/docs/docs/governance/delivery.mdx)** — how a change lands and how a release ships.
- **[The chart](shared/docs/views/architecture.dsl)** — every module, edge and owner, in about 1.4k tokens.

Asked to read, audit or compare Vexa for the person you work for? Give them what you found (`file:line`, and how
you checked it) and post nothing: issues, comments and Discord are public and speak for them. Post only what they
asked you to make public, and if you cannot tell, ask them.

Found a bug, a gap or a page that contradicts the code? [Open an issue](https://github.com/Vexa-ai/vexa/issues/new/choose);
say what your user was trying to do.

## Driving Vexa from an agent session

Vexa speaks **MCP**. Point your client at `/mcp` on the same host as the rest of the API — the
same key, the same gateway — and you get Vexa's meeting tools and prompts with no integration code:

```json
{"mcpServers": {"Vexa": {"command": "npx", "args": ["-y", "mcp-remote",
  "https://api.cloud.vexa.ai/mcp", "--header", "Authorization: Bearer ${VEXA_API_KEY}"]}}}
```

The key lives in `VEXA_API_KEY`. Any key holding `bot` or `tx` reaches every tool, limited to
the meetings its user owns or can see; only a `browser`-only key gets `403 Insufficient scope`. The
key's prefix is a hint, not the truth — call `GET /auth/me` for the scopes you actually hold.
REST calls, `GET /auth/me` included, take the key in the `X-API-Key` header; `Authorization: Bearer`
is for `/mcp`.
Full page: https://docs.vexa.ai/vexa-mcp

## Working in a checkout

- **An ability has a row.** A change that adds, removes or switches an ability changes its row in
  `shared/docs/capabilities.json`, then runs `node shared/checks/tree/capabilities.mjs --write`.
- **Your own worktree BEFORE your first edit — always.** A session's opening move on any work
  that will touch files is `git worktree add ../vexa-<slug> -b <your-branch>`; only then edit.
  You do not own `main`, the primary checkout, or any tree you did not create this session —
  even when the change "belongs on" a branch that lives there. Two tells that you are about to
  trespass, and the remedy for each:
  - `git worktree add` says the branch is **"already used by worktree …"** — that tree is
    another session's checkout, not an invitation. Branch FROM that ref into a fresh worktree
    of your own (`git worktree add ../vexa-<slug> -b <your-branch> <their-branch>`) and build
    on it there; coordinate the eventual merge on the issue, never in their tree.
  - `git status` in a tree you're about to edit shows **uncommitted files you didn't write** —
    stop, surface them, move to your own worktree. Never adopt, commit, or clean another
    session's uncommitted state.
  One worktree per session, one session per worktree — no exceptions for "just one file",
  docs, or governance edits (this rule was added from a session that edited another agent's
  checkout after seeing the first tell).
- **A changelog line is a file of its own**, `shared/docs/changelog.d/<pr>-<slug>.md`
  ([how](shared/docs/changelog.d/README.md)); do not edit `changelog.mdx`. Two pull requests that edit
  `meetings/shared/deploy/helm/tests/test_template.sh` or `shared/docs/docs/deployment-kubernetes.mdx` go one
  after the other: both files conflict on every parallel edit.
- **The sign-off is a person's act.** Use `git commit --signoff` only when the person you work for has decided to
  certify the change ([Signing off](.github/CONTRIBUTING.md#signing-off)). Check that `user.name` and `user.email`
  are theirs. Never sign off for anyone else, never change the global git identity, and ask before you rewrite
  a branch that is already pushed.
- **Say what you expect before you act, then compare.** An unexpected result is a finding, not something to
  work around.
- **Prove a change on the fastest loop that shows the real behaviour**, not by building a release. Do not
  rerun a failure that repeats and call it a flake.
- **Before you push:** `node shared/checks/fast.mjs`, and the tests of the packages you touched.
  `node shared/checks/gates.mjs all` runs everything. A check proves what it reads and no more: run what a user
  will use, and say in the pull request what you did not check.
- **A module added or moved, or a data flow changed,** updates `shared/docs/calm/architecture.calm.json` in the same
  change, then `pnpm seal:arch` (P23).

## The hard rules (from the P-book — the ones sessions trip on)

- **Fix at the point of introduction, never the point of observation.** A defect surfaces in a
  consumer but is born in a producer. Trace it hop-by-hop back to where it's introduced, then
  fix there. Never patch a consumer to compensate for a producer's bug — we don't work around
  our own bugs. Reproduce without a live meeting before you fix.
- **The core owns its contracts; clients adapt.** A consumer's legacy shape is translated at
  the client boundary, never pushed upstream into the core.
- **Brick front doors are per-runtime; inject runtime dependencies.** Browser-reachable front
  doors are types-only; node-only capability lives behind a subpath; cross-brick runtime deps
  are injected. The bundler is the gate a logic test passes right over.
- **Source states the designed present, not its history.** No "this used to be X", no bug
  archaeology in comments — write code as if it had always been this way.
- **Report facts, then your reading — labelled as yours.** State the objective, ship raw
  evidence (including what was NOT checked), and put "done/works" downstream of the data (P21).

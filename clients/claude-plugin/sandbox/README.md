# sandbox — `vexa-sandbox`, the test person's own MCP server (P126)

A local stdio MCP server shipped with Vexa Live (`../.mcp.json`). It lets the main agent spawn a
subagent that acts as **one of the person's test people, not as the person**, with no sign-in and
no MCP setup. A Claude Code subagent shares its parent's MCP connections, so without this it would
act as the owner. The plugin's `vexa-sandbox` agent (`vexa-sandbox.agent.md`, declared under `agents` in `../.claude-plugin/plugin.json`; it lives here, not in an `agents/` folder, because Claude Code loads every `.md` there as an agent, a README included) is allowed only
this server's tools; the `sandbox` skill (`../skills/sandbox/SKILL.md`) is the main agent's flow.

The tool limit is the harness keeping the subagent to the test credential on the same Mac that
holds the owner's. It guards against mistakes; it is not a security boundary. The wall is the
test bearer (below).

## Contracts

One on each side, and nothing else (`scripts/check-isolation.js` holds it):

| Side | Contract | Shape |
|---|---|---|
| in | MCP over stdio | newline-delimited JSON-RPC 2.0: `initialize`, `ping`, `tools/list`, `tools/call`. It offers exactly the tools in `src/tools.json` (whoami, search, get_node, walk, count, put_node, edit_fields, put_link, add_fact, batch, report_friction), each with the brain's own input schema plus one argument, `sandbox`. |
| out | the brain's `/mcp` | one JSON-RPC `tools/call` POST per call, `Authorization: Bearer <test token>`, `MCP-Protocol-Version: 2025-06-18`, no cookie, no redirect. A 401 means the token ended. `test/contract.mjs` states what the sandbox relies on (C1–C4). |

**The sandbox file, `sandbox-file.v1`** — the one credential it reads, written by the main agent:

- `{"v": 1, "mcp": "https://<host>/mcp", "person": "<test person id>", "token": "vxa.…", "expires": <unix seconds>}`
- a per-session scratch place (the session's scratchpad), never inside a git repository or the
  working folder; the name ends in `.vexa-sandbox.json`; a regular file, owned by the user, mode
  600, in a folder no one else can write; at most 16 KiB. Any other file is refused (`src/sandboxfile.mjs`).
- removed at clean-up, and useless within 1 h regardless (the token's own life).
- its value is never printed to chat, a log, an answer or the subagent's prompt: the subagent gets the path.
- `mcp` is https, or http only to this machine (the double). The sandbox checks once per token,
  with `whoami`, that the bearer acts as the file's `person`; an owner's token written by mistake is refused.

It reads no other credential: not the owner's connector, not `~/.claude.json`, not the
environment's tokens. The one environment variable it reads is `VEXA_SANDBOX_FILE`, a default
path when a call passes none. The sandbox is chosen per call because several sandboxed subagents
share the one server a session starts.

**Expired or ended token:** answered as an `isError` result naming what to do —
`token-expired` (checked locally from `expires`, no call made) or `token-ended` (the brain's 401):
the main agent calls `test_account_new` with `person` and rewrites the same file.

## The wall is in core, not here

Checked at brain `cb96e05c` (sandbox-agents-a2-1129). The sandbox's declared list narrows what a
subagent is offered; it does not rely on leaving tools out:

- A test token acts only as its test person while its owner's credential lives:
  `core/api/mcpauth.py:217` (a token of mode t goes to `test_caller`), `:230-240` (`test_caller`:
  the id recomputes from the owner; the owner's credential is re-checked by `signin.owner_bound`).
- A test token cannot mint tokens, test people or enter links: `core/api/signin.py:531`
  (`owner_cred` takes a connector token only when it is not a test token) and `:533` (403 otherwise).
- A bearer reaches no human door for connections: `core/api/connections.py:697-698` (any
  `Authorization` header: 403) and `:234` (`door_session` returns nothing for a request with one).
- A test session is never a connections sign-in session: `core/api/signin.py:341` marks a test
  session open, and `core/api/connections.py:225` (`the_session`) refuses open sessions.
- Open point for slice C: `door_session` (`connections.py:230-238`) admits an open person's
  **browser** session, a test session included, at `/api/broker-grants/<id>/authorize`
  (`:105`, `:700-701`). That is a browser path (after `test_account_enter`), never reachable with
  the test bearer.

## Known gaps

- **Nobody sweeps an abandoned test person.** If the main agent dies mid-run, its sandbox file
  is useless within 1 h, but the test person stays live and counts toward the cap of 5. The
  owner's erase of their own test people is X8, not built; until then the skill reuses live
  test people (`test_accounts`, then `test_account_new` with `person`) instead of making new ones.
- Revocation is per brain process (prod runs 2): a signed-out owner's test token can keep working
  on the other copy for up to 1 h.
- Needs `node` 18 or later on `PATH` (built-in `fetch`). Without it the server doesn't start and
  the rest of Vexa Live is unaffected.

## Run it

- `node --test test/*.test.mjs` — the server against the `/mcp` double (`test/double.mjs`), no brain running.
- `node scripts/check-isolation.js` — the brick's boundary.
- `VEXA_SANDBOX_CONTRACT_FILE=<abs path> node test/contract.mjs` — the same contract against a real brain.

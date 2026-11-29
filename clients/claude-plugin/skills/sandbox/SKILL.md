---
name: sandbox
description: Spawn a subagent that acts as one of your Vexa test people, not as you — no sign-in and no MCP setup (P126). Use when the person asks to try something as a new user, test onboarding or a flow in a clean account, "do this in a sandbox / test account", or to put their browser inside a test account. Covers making or reusing the test person, the sandbox file, spawning the vexa-sandbox agent, a token that ran out, entering it in the browser, and cleaning up.
---

# Sandboxed agent: a subagent that is one of your test people

A subagent shares your MCP connections, so on its own it would act as you. This flow gives it
one credential only: a test bearer for one of your test people, through the plugin's own
`vexa-sandbox` server. The person sets nothing up and signs into nothing.

**The tool limit is the harness keeping the subagent to the test credential on the same Mac that
holds yours. It guards against mistakes; it is not a security boundary. The wall is the test
bearer:** it names only the test person, lasts at most 1 h, ends with your own sign-in, and cannot
make more tokens or test people.

Your Vexa connection here is the brain server that offers `test_account_new`, `test_accounts` and
`test_account_enter` (for example `vexa-brain`). No such tools: say in one line that this Vexa
doesn't offer test accounts yet, and stop.

## 1 · A test person: reuse first

1. Call `test_accounts`. It lists your live test people, oldest first: `{accounts: [{person, n, at}]}`.
2. One is listed and the task doesn't need a brand-new empty account: call
   `test_account_new` with `person` set to it. That makes a fresh token for it; no person is made.
3. None is listed, or the task needs a clean one: call `test_account_new` with no arguments.
   The answer is `{person, token, expires}` (expires: seconds since 1970, at most 1 h away).
4. **At the cap** (a refusal saying at most 5 test accounts at once): reuse the oldest listed one
   (step 2). If the task truly needs an empty account, tell the person in one line that all 5 are
   in use and test accounts can't be deleted yet, and go on with the oldest.

## 2 · The sandbox file (a credential)

- **Where:** this session's scratchpad folder (the system prompt names it), in a subfolder
  `vexa-sandbox` made with `mkdir -m 700`. No scratchpad: `mktemp -d`. Never inside a repository
  or the working folder; `vexa-sandbox` refuses a file there.
- **Name:** `<person>.vexa-sandbox.json`.
- **Contents**, written with the Write tool (never with echo, a heredoc or any shell command that
  carries the token):
  `{"v": 1, "mcp": "https://<host>/mcp", "person": "<person>", "token": "<token>", "expires": <expires>}`.
  `<host>` is your Vexa brain's host: `brain_whoami` answers it as `host`.
- Then `chmod 600 <path>`. `vexa-sandbox` refuses any other mode, a symlink, or a folder others can write.
- **Never** print the token to the chat, a log or a file other than this one, and never put it in
  the subagent's prompt. The subagent gets the **path**.

## 3 · Spawn the subagent

Agent tool, the plugin's `vexa-sandbox` agent (listed as `vexa-live:vexa-sandbox`). The prompt:
the task, and «Your sandbox file: `<path>`. Pass it as `sandbox` on every call.» Its tools are only
`vexa-sandbox`'s, so it cannot reach your Vexa connection by mistake.

Several sandboxes at once are fine: one file each, one path per subagent.

## 4 · Put the person's browser inside it (when they want to look)

Call `test_account_enter` with `person`. The answer's `url` is a one-time link, about 2 minutes,
that opens only in a browser already signed in to Vexa as the person: open it there (`open <url>`
on a Mac). The panel shows the test-account bar on top, with «Back».

## 5 · The token ran out

Test tokens last 1 h at most and end when your own sign-in ends. The subagent then reports
`token-expired` or `token-ended`. Call `test_account_new` with `person`, rewrite the **same**
file (Write, then `chmod 600`), and continue the subagent (SendMessage) or spawn it again.

## 6 · Clean up

When the work is done, or the person says stop: `rm -f <path>` and remove the `vexa-sandbox`
folder if it is empty. Say in one line that the test person stays: deleting test accounts is not
built yet. A file left behind by a run that died is useless within 1 h either way.

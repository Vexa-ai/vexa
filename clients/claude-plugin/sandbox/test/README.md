# test

`node --test test/*.test.mjs` runs `vexa-sandbox` against a double of the brain's `/mcp`, with no brain running.

- `double.mjs` — the `/mcp` double: plain JSON answers per POST, the brain's 401 and challenge for a bearer it doesn't know or that ended, the brain's own tool list (`fixtures/`), whoami, and the core's refusal of `test_account_*` from a test token.
- `contract.mjs` — what the sandbox relies on from `/mcp` (C1 the declared tools and their schemas are offered, C2 whoami names the test person, C3 a test bearer can't mint, C4 a bad bearer is a 401). The tests run it on the double; `VEXA_SANDBOX_CONTRACT_FILE=<abs path> node test/contract.mjs` runs it on a real brain, read-only.
- `sandbox.test.mjs` — the sandbox file's rules, the declared list, what goes out (the test bearer only, no `sandbox` argument), expired and ended tokens, an owner's token refused, the stdio server end to end.

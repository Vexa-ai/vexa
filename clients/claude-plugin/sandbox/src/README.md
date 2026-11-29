# src

- `server.mjs` — the front door: the stdio MCP server (`initialize`, `ping`, `tools/list`, `tools/call`), one test person per call's `sandbox` file.
- `sandboxfile.mjs` — reads and checks the sandbox file (`sandbox-file.v1`): where it lives, its mode, its contents, the `/mcp` address.
- `upstream.mjs` — the one outbound call: a JSON-RPC POST to the brain's `/mcp` with the test bearer.
- `tools.json` — the declared tools, with the brain's own input schemas at cb96e05c. Only these are offered.

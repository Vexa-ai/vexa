# MCP test fixtures

`tools-list-v0.12.json` — the tool names every scoped key saw in `tools/list` on 0.12 (captured on the production rehearsal of the 0.12 contract; names only, sorted). `tests/test_tool_visibility.py` holds the production allow-list to it.

`flows-tools.json` is the `mcp.tools.v1` manifest of a flows engine, as it serves it at
`/.well-known/mcp-tools.json`; the assembly tests stand it in for the running service.

- **The first MCP requests after a start are answered.** Requests that reached a fresh MCP replica together, or while it
  was busy starting, could get `500`. They now wait for it, and get `503` with `Retry-After` when it does not start.

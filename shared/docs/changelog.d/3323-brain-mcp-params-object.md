- **Brain: an MCP tool call whose params or arguments are not an object gets an error, not a 500.** A `tools/call` whose
  params are not an object now answers the JSON-RPC error `-32602` ("params is an object"), and one whose `arguments` are
  not an object gets the tool error `400` ("arguments is an object"), instead of HTTP 500.

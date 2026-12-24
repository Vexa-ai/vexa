- **A slow service behind the gateway is named in time.** A forwarded API call now has one 30-second deadline from
  its arrival, the key check and reconnects during a service restart included (a route with its own deadline, such
  as transcribe, keeps it). Every MCP tool waits 35 seconds for its call and the gateway's `/mcp` route 40, so an
  agent gets the gateway's 504 that names the slow hop, not an anonymous timeout. A 504 on a request that changes
  something says that the request may have been carried out, rather than inviting a retry.

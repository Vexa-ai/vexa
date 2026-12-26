- **MCP: a tool provider that answers but cannot be served is no longer logged every 30 seconds.** The service
  keeps asking it on every refresh and logs the failure when it is new or changes, and the same failure again once an
  hour, so the log still shows it without filling with the same line.

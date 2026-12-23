- **Public `GET /status` and an `X-Vexa-Maintenance` header during maintenance (#1964).** The gateway
  now answers `GET /status` without a key — `operational`, `maintenance` or `degraded`, per component —
  and, while an update or incident is announced, stamps `X-Vexa-Maintenance: <id>` on every HTTP reply.
  See [Status](/api/status).

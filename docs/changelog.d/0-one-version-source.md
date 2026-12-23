- **Services that state a version now state the release's.** agent-api, the runtime, meeting-api, the
  CRM, flows-api and the transcription service give the release's number in their OpenAPI document,
  where they answered `0.12.0`, `0.13.3`, `0.1.0` or `1.0.0`; the client info the agent sends to Codex
  carries it too, where it said `0.12`. The gateway, admin-api, the MCP service and the standalone
  transcription collector state no version, so their OpenAPI documents still show the framework's
  default. Service titles no longer carry a number: the MCP server names itself `Vexa MCP Service` and
  admin-api's root route answers `Vexa Admin API`, both without `(v0.12)`. The number is set in one
  place, the `VERSION` file at the root of the repository.

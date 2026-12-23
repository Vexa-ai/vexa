- **Every service reports the release it belongs to.** The version each service gives in its OpenAPI
  document is the release's own number; agent-api, the runtime, meeting-api, the CRM, flows-api and the
  transcription service answered with `0.12.0`, `0.13.3`, `0.1.0` or `1.0.0`. Service titles no longer
  carry a number: the MCP server names itself `Vexa MCP Service` and admin-api's root route answers
  `Vexa Admin API`, both without `(v0.12)`. The number is written once, in the `VERSION` file at the
  root of the repository.

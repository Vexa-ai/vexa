- **The CRM and the flows engine are removed.** The CRM (`/crm/*`, its MCP tools, its panel data and its
  outbox) and the services flows-api, flows-worker and flows-mailbox are gone from Compose, Lite and the
  Helm chart, with the settings that served only them. No table or column is dropped. Helm refuses
  `flows.enabled`, `crm.enabled` and `adoptionPanel.enabled`. See [Upgrading to 1.0](/upgrade-to-1-0).
- **An external flows engine can still be connected.** Give its address (`flows.apiUrl` on Helm,
  `VEXA_FLOWS_API_URL` and `FLOWS_API_URL` elsewhere): events, its MCP tools and the gateway's service door
  work as before. See [External flows engine](/configuration#external-flows-engine).
- **Helm keeps an earlier release's workspaces claim.** `helm upgrade` finds it and keeps it. A render with
  no cluster (`helm template`, GitOps) stops until `agentWorkspaces.claim` says `none` or `kept`.
- **Deleting an account no longer calls a CRM.** Identity still erases everything it stores about the
  person, their organization of one included. A company organization stays.

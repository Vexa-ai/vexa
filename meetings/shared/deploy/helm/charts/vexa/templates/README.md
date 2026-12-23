# templates

What the chart renders: one folder per service, and one each for what no single service owns.

- `dashboard/` — The dashboard (off by default)
- `gateway/` — The public API door
- `helpers/` — Named templates the others use
- `identity/` — Users, API keys and sign-in
- `keys/` — The key pair the gateway signs with
- `livekit/` — The media server for in-app calls (off by default)
- `mcp/` — The MCP server
- `meeting-api/` — Bots, transcripts and recordings
- `network/` — Who may talk to whom
- `runtime/` — Starts bots as pods
- `stores/` — Postgres, its pooler and redis, when the chart runs them
- `pdb.yaml` — How many pods of each service may be down at once
- `secret.yaml` — Every secret value a service reads, minted once or taken from the operator
- `validate-storage.yaml` — Renders nothing: refuses an install without your own object storage (`storage.s3`)
- `_helpers.tpl` — The named templates that are not in `helpers/`

The other files here belong to optional parts that run beside the meetings services: the agent service, flows, the CRM,
signals, the credential broker and the adoption panel.

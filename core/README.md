# core — the agent side of the platform

The domains around the meeting services: each groups its own code and publishes its contracts in
`core/<domain>/contracts/`.

| Domain | Role |
|---|---|
| [`agent/`](agent/) | **execution** — agent-api · sandboxed worker (scoped identity + a mounted workspace) |
| [`workspaces/`](workspaces/) | the workspace store an agent works in |
| [`flows/`](flows/) | reactions to events: the flows API, its worker and the mailbox |
| [`crm/`](crm/) | the customer records service |
| [`signals/`](signals/) | live signals read from a transcript |
| [`account/`](account/) | the routes of the account surface |
| [`seam/`](seam/) | an offline check of the seam between services |

The rest of the backend is elsewhere: the meeting services, the gateway, identity and the runtime in
[`meetings/`](../meetings/), the state core in [`brain/`](../brain/).

## `core/` is an ORGANIZING folder, not a domain

It owns **no code and no contract of its own** — it only groups. The bounded-context rules (P1–P3) and
the dependency seam apply **per domain, one level down**: a domain's internals (`services/`,
`modules/`) may import only its own code, another domain's `contracts/`, and
`meetings/shared/contracts` — never another domain's internals (`gate:graph`).

_See the [architecture docs](../shared/docs/docs/architecture/README.md) for modules, dispatch, execution, and governance._

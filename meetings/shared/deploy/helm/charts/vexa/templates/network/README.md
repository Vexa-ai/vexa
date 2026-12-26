# network

Who may talk to whom. With `networkPolicy.enabled` everything that is not named here is closed.

- `namespace.yaml` — Closes the namespace, then opens what the services call out to, the pods that face people, and the way to each internal service, Postgres, its pooler and redis
- `ingress-services.yaml` — Who may reach the Meeting API and the services beside it that take calls from inside only
- `workloads.yaml` — Who may reach the runtime and the bots, and what a bot may call
- `ingress.yaml` — The public host names

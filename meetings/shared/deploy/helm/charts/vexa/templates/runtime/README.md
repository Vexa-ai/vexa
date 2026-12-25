# runtime

Starts bots as pods.

- `daemonset-bot-seccomp.yaml` — Puts the bots' system-call profile on every node that may run one
- `deployment.yaml` — The pods
- `rbac.yaml` — What it may do in the cluster: the pods it starts, and nothing else
- `service.yaml` — The address inside the cluster
- `service-browser-sessions.yaml` — The sign-in browsers' names inside the cluster, while bot accounts can be used

# vexa_runtime

The Runtime: starts, watches and ends workloads (runtime.v1), and fires scheduled HTTP calls
(schedule.v1). It never knows what a workload does: a profile name stands for an image or a command.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `__main__.py` | `python -m vexa_runtime`: reads the settings, chooses the backend and serves |
| `app.py` | every route on one screen, and what signs an outgoing event |
| `backends/` | how a workload actually runs: a container, a Pod or a child process |
| `ops/` | deploy hooks that run in the runtime image |
| `profiles/` | what a kind of workload is given beyond its spec |
| `scheduler/` | an HTTP call kept until it is due, then fired |
| `service/` | the handlers behind the routes, the credential, the check of the settings, the metrics and the log lines |
| `spec/` | the caller's part of a workload: its shapes, its env, its mounts |
| `version.py` | the version the service says it is |
| `workload/` | a workload's life: its states, its record, its limits and its events |

A folder uses only those after it in this order: service and scheduler, workload, backends, profiles, spec.
Two places do not hold to that yet:

- `profiles/runnable.py` and `profiles/deployment.py` read the Pod placement from `backends/k8s/placement.py`.
- The backends read the declared settings from `service/declared_settings.py`: `backends/stop_grace.py`,
  `backends/docker/backend.py`, `backends/k8s/backend.py` and `backends/k8s/secrets.py`.

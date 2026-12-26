# service

The HTTP side of the Runtime: the handlers behind its routes, its keys, the check of its settings, its
metrics and its log lines.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `caller_auth.py` | who may drive the Runtime, and the signature on the events it sends |
| `config.v1.json` | the settings this service reads, each with its kind and its default |
| `declared_settings.py` | the shared check of the settings, applied to `config.v1.json` |
| `health.py` | `/health`: the backend, the store and the scheduler, the capabilities, and the bots' seccomp profile |
| `logs.py` | this service's log lines: the shared log (`vexa_shared.logs`) under the name `runtime` |
| `metrics.py` | counts of workload starts, served at `GET /metrics` in Prometheus text format |
| `schedules.py` | the schedule routes |
| `workloads.py` | the workload routes: one HTTP answer for each failure |

# Runtime

The Runtime starts a workload, watches it and stops it, and tells the caller about every change of state.

## Why it exists

The Meeting API needs a Bot in a meeting, but it should not know how to start a container, a Kubernetes Pod or a
child process, how to stop one cleanly, or how to find it again after a restart. The Runtime is the one place that
knows.

It is mechanism, not policy. A caller names a **profile** (a kind of workload, such as the meeting bot) and sends a
spec. What differs between kinds of workload is data on the profile. What a caller may not decide (where a Pod is
placed, who a child process runs as) comes from the Runtime's own settings.

Beside that it keeps scheduled jobs: an HTTP call that waits until it is due and is then fired, once or on a cron.

## How it works

1. A caller sends `POST /workloads` with a spec: a profile name, env and resources. Every route but `/health`, `/live`
   and `/metrics` requires the caller credential, a bearer token (`RUNTIME_API_TOKEN`). The Runtime does not start
   without one.
2. **Service** checks the credential and hands the spec to `Runtime.create`. `app.py` is the route table, on one
   screen; `service/` holds the handlers.
3. **Workload** moves the workload through its states: `starting`, then `running`, or `stopped` with the reason
   `start_failed`. It resolves the profile name in **Profiles** and records the spec and the status.
4. A **Backend** starts it: as a child process, a Docker container or a Kubernetes Pod. One is chosen at the start
   (`RUNTIME_BACKEND`, default `docker`). It applies the profile's data, and uses **Spec** for the env keys a caller
   may set, the mounts and a safe name.
5. Every change of state becomes an event. `workload/events.py` delivers it to the workload's `callbackUrl`, signed at
   each attempt (`X-Runtime-Signature`) with a secret of its own (`RUNTIME_CALLBACK_SECRET`). One the receiver does not
   accept is tried again every five seconds, for an hour. A workload that ends by itself is noticed within about ten
   seconds, with no one asking for it. With Redis, waiting events outlive a restart.
6. `stop` goes `running` → `stopping` → `stopped`: terminate, wait `RUNTIME_STOP_GRACE_SEC`, then kill. `destroy`
   removes the backend's resources. `workload/limits.py` stops a workload that has been idle or alive longer than its
   spec or its profile allows, checked every five seconds. No route reports activity yet, so an idle limit counts from
   the start. With `RUNTIME_STOPPED_RETENTION_SEC` set, finished meeting bots are removed after that time.
7. After a restart, `adopt` records again the workloads still found on Docker or Kubernetes. The profile, the
   `callbackUrl`, the limits and the start come from a record that each workload carries (the container label or Pod
   annotation `runtime.launch`, with no env in it), so its events and its limits go on. While two runtimes serve during
   a rolling update, both may report the same end.
8. **Scheduler** is separate from workloads: `POST /schedule` stores a job, a ticker fires each due job's HTTP
   request, retries with backoff, and arms a cron job again. It needs Redis; without it the schedule routes answer 503.

`__main__.py` chooses the backend and the stores and starts what happens on its own, each in a thread of its own: due
jobs, undelivered events, limits, workloads that ended by themselves, and the removal of finished bots.

## The tree

[`vexa_runtime/`](vexa_runtime/README.md) is the package. Each folder in it has a page that says why every file exists.
`tests/` holds the tests. The `Dockerfile` is run from the repository's root, since the image also holds the shared
library. `remove-stack-bots.sh` removes the bot containers of one Compose stack, found by the runtime's labels and that
stack's networks; the root `make destroy` runs it before it removes the stack.

## Doors and seams

| Direction | The other side | By which contract |
|---|---|---|
| in | Meeting API | `runtime.v1`: `POST /workloads`, `GET /workloads`, `GET /workloads/{id}`, `POST /workloads/{id}/stop`, `DELETE /workloads/{id}`; bearer token required |
| in | a caller with the same token | `schedule.v1`: `POST /schedule`, `GET /schedule`, `DELETE /schedule/{job_id}` |
| in | anyone | `GET /health`, `GET /live`, `GET /metrics`; no token |
| out | the workload's `callbackUrl` | `runtime.v1` `RuntimeEvent`, signed with `X-Runtime-Signature` |
| out | the target of a scheduled job | the HTTP request the `schedule.v1` job carries |
| out | Docker, Kubernetes, or a child process | the Backend port (`vexa_runtime/backends/port.py`) |
| out | Redis | pending events and scheduled jobs; without it events wait in memory |
| out | logs | one JSON line per event |

The contracts are in [`../shared/contracts/`](../shared/contracts): `runtime.v1` and `schedule.v1` are the Runtime's own.

## What a caller may not decide

- **Placement and store.** A spec's env never carries `VEXA_WORKSPACE_MOUNT_*` or `RUNTIME_K8S_*`; they are dropped.
- **Mounts.** Every mount must sit under the Runtime's own store target (`VEXA_WORKSPACE_MOUNT_TARGET`). One with a host
  source of its own must name one of `RUNTIME_EXTRA_MOUNT_SOURCES`. A workload sees only the mounts of its own spec, on
  all three backends: one bind per mount on Docker (Docker 26 or newer for a store on a named volume), one `subPath` per
  mount on Kubernetes, and a uid per user with a gid per shared workspace for child processes.
- **Who a child runs as.** A root Runtime starts no child as root. Each gets a uid, a private HOME and no new
  privileges; one that cannot be given these is refused.

## What it does not do

- It does not know what a meeting or a transcript is.
- A Pod never brings itself back: it runs with `restartPolicy: Never`.
- It keeps no metrics across a restart, and no workload, user or meeting id is ever a metric label.
- It never hands the caller credential or the event secret to a workload.
- It does not reach a child process that has left its workload's process group.

## Run and check it alone

```bash
python -m vexa_runtime        # serves on 0.0.0.0:8090; needs RUNTIME_API_TOKEN and RUNTIME_CALLBACK_SECRET
uv run pytest -q              # contract examples, unit tests, and a real child process through every state
```

`tests/test_docker_backend.py` starts real containers and is skipped where there is no Docker.

## Trusted keys for bot bundles

A meeting bot runs a signed bundle only when a key in its image's `hot/keys.json` signed it. The published image holds no key.

- **Kubernetes:** `RUNTIME_K8S_BOT_KEYS_CONFIGMAP` names a ConfigMap that holds one file, a list in the same form. It is mounted read-only
  over the image's file, in meeting bots only. The runtime reads the ConfigMap before each start and needs `get` on it. If it is missing or
  malformed, the bot starts with its image's own list, and the reason is in the runtime's log.
- **Docker and processes:** nothing is mounted. The bot reads the list its image or its install holds; to trust a key, make the bot image
  with a list of your own (`hotkeys` in `meetings/bot/Dockerfile`).

A launch request can neither set nor see this.

# tests

What a render must hold, and a run on a locked-down cluster. `run.sh` needs no cluster, only `helm`.

- `hardened-cluster/` — Installs and uses Vexa on a cluster that allows almost nothing
- `recording_roundtrip.py` — Uploads, plays and deletes a recording through an installed release; runs inside the meeting-api pod
- `run.sh` — Runs every `test_*.sh` here and fails if one fails
- `s3-fixture.yaml` — An object store for test installs only: an install from `values-test.yaml` needs it first, and its header has the commands
- `test_browser_sessions.sh` — The sign-in browser is reachable only while one can be opened, and then only from meeting-api
- `test_helm_lint.sh` — The chart lints
- `test_image_digests.sh` — Every image can be pinned by digest, and what must be refused is refused
- `test_probe_names.sh` — `make probe SURFACE=helm` reaches the gateway, admin-api and Secret a render names
- `test_redis_security_context.sh` — The Redis pod's and container's rights
- `test_template.sh` — Everything else a render must hold or refuse: storage, secrets, sign-in, network rules, the runtime and its bots
- `image_paths.py` — Every module and path the chart runs is in its image, by the image's Dockerfile; `test_template.sh` runs it

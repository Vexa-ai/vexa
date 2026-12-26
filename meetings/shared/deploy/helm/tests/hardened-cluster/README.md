# hardened-cluster

Installs and uses Vexa on a cluster that allows almost nothing, the way a bank runs one.

**Concern:** prove that Vexa installs and works where a bank's platform allows only what a bank
allows. A person starts it before a release: **bank-ready = `run.sh all` green on the exact release
sha.** It runs on one machine (a kind cluster of its own), in about half an hour, with no internet
reach from any Vexa Pod.

## What the profile enforces

| # | Constraint | How it is enforced here |
|---|---|---|
| 1 | The app's database user is not a superuser | The bank's own Postgres 16 (`bank-db`). `vexa` owns its database and holds no other right: no `CREATEROLE`, no `CREATEDB`. |
| 2 | Non-root under a restricted policy, like OpenShift `restricted-v2` | Pod Security Admission `restricted` (enforce) on the namespace, plus a mutating webhook (`stub/admission.py`) that does what restricted-v2 does: refuses privileged, host namespaces, hostPath, added capabilities, a uid outside the namespace's random range and any seccomp but `RuntimeDefault`; then injects that uid, `runAsNonRoot`, no escalation, `drop: [ALL]`, `RuntimeDefault` and `fsGroup`. Containers the chart renders read-only get a read-only root filesystem. The chart runs with `values-openshift.yaml` (`deliver: false`). |
| 3 | No egress except declared endpoints | Calico (kindnet enforces no NetworkPolicy). A platform `default-deny` egress in the namespace, and the chart's own policies with every public address excepted (`values.yaml`): DNS, the release's own Pods, the bank's services and the API server (runtime) only. |
| 4 | A corporate CA | A self-signed CA, given as `global.extraCA`. The STT serves a certificate it issued and nothing else. |

The deployer is a ServiceAccount with exactly the Role in
[Required permissions](../../../../../../shared/docs/docs/deployment-kubernetes.mdx) — nothing cluster-scoped.

## The journey (each a PASS/FAIL row in the report)

1. `helm install` as the deployer, `--wait`; the resulting database roles.
2. Posture: every container's uid, escalation, capabilities, seccomp, read-only root fs; a privileged
   Pod refused; the deployer's reach; egress allowed to the bank's services and refused to public
   addresses; the bank's endpoints untrusted without the corporate CA.
3. A person and their API key, made through admin-api.
4. A meeting bot (the mock bot, `mock:normal`) through `active` to `completed`, with a transcript
   segment.

## Run it

```bash
docker build -f meetings/bot/Dockerfile.mock -t vexaai/mock-bot:$TAG .   # plus the release images at $TAG
IMAGE_TAG=$TAG BANK_CLUSTER=bank-profile meetings/shared/deploy/helm/tests/hardened-cluster/run.sh all
# or: make bank-profile IMAGE_TAG=$TAG
```

On one test host (2026-10-23) a full run took 24 minutes, about 10 of them loading ~6 GB of images into the
node; the node held 9.7 GB of images and idled at 1.4 GiB of memory, capped at 8 CPUs and 24 GiB.

**Not proven for 0.15 yet.** That run was of an earlier release. With 0.15 only the chart's render with these values was
checked (values-openshift.yaml with values.yaml: 40 objects, no refusal). `install`, `check`, `journey` and `uninstall`
have not run: the last attempt, on a busy host, stopped at `up`, because kind needs free inotify instances and root had
none left (`fs.inotify.max_user_instances`). Until `run.sh all` is green, 0.15 is not shown to install under this profile,
to work without internet reach, or to need no more rights than the table above.

`run.sh` with no argument lists the steps (`up`, `db`, `install`, `check`, `journey`,
`uninstall`, `down`). `KEEP=1` leaves the cluster up for debugging. It checks that its docker subnet
and the Pod/Service ranges are free before it creates anything, and `down` removes only its own
cluster and network.

## Files

- `manifests/` — What the cluster admin applies first
- `stub/` — Stand-ins for what the cluster runs beside Vexa, and the person's side of the journey
- `run.sh` — The run, step by step
- `values.yaml` — The settings the install uses, on top of `values-openshift.yaml`

## What it does not enforce

- **Not OpenShift.** The SCC is emulated by a webhook; SELinux MCS labels, the OpenShift router and
  `oc` are absent. A real OpenShift run is still worth doing before a bank's first install.
- **One node.**
- **Sign-in.** The person and their key are made through admin-api. The dashboard is installed and held to
  the same posture; nobody signs in to it here.
- **The mock bot.** No browser, no real meeting, no audio through STT: the bot's join, capture and
  transcription paths are not exercised (the STT stub is only reached for TLS and egress).
- **S3 is plain HTTP**, in the bank's namespace.

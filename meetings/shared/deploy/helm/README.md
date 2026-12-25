# meetings/shared/deploy/helm — the v0.12 control-plane chart (Kubernetes)

The `helm` target of the lite/compose/helm trio: the full v0.12 stack as a Kubernetes release —
the control plane **gateway · admin-api · meeting-api · runtime**, the **dashboard** web
UI, and infra (`postgres:17` · `valkey:8`); recordings go to **your** S3 bucket (`storage.s3`). The **dashboard** is
the human front door (Next.js; signs people in through admin-api and reads the gateway); the gateway stays the API front door for programmatic use. The difference from compose
is the **spawn substrate**: on k8s the `runtime` launches the bot as a **Pod** (via
`kubectl`, under a chart-provided ServiceAccount/RBAC), selected by `RUNTIME_BACKEND=k8s` — not the
host Docker socket.

- `charts/` — The chart, `vexa`
- `tests/` — What a render must hold, and a run on a locked-down cluster
- `Makefile` — Lint, render, test, install

## Chart

[`charts/vexa`](charts/vexa/) — the full multi-service deployment. Production-hardened scaffolding
carried from the 0.10.6.3 baseline: zero-downtime `RollingUpdate` (maxSurge 1 / maxUnavailable 0),
PodDisruptionBudgets on stateless services, the Redis durability paired invariant, secret-sourced
DB/admin/provider credentials, optional PgBouncer for managed Postgres.

## Quick start (any cluster)

```bash
# 1. Pin the image tag your build produced (build-once promotion), fill secrets, and point
#    storage.s3 at your bucket (vexa-s3 = a Secret with AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY).
helm upgrade --install vexa meetings/shared/deploy/helm/charts/vexa -n vexa --create-namespace \
  --set global.imageTag=YYMMDD-HHMM \
  --set secrets.adminApiToken=$ADMIN_TOKEN \
  --set secrets.internalApiSecret=$INTERNAL_API_SECRET \
  --set secrets.transcriptionServiceToken=$STT_TOKEN \
  --set storage.s3.endpoint=https://s3.eu-central-1.amazonaws.com \
  --set storage.s3.bucket=my-vexa-recordings \
  --set storage.s3.existingSecret=vexa-s3 \
  --wait --timeout 10m

# 2. Watch it come up, then probe the front door.
kubectl -n vexa rollout status deploy/vexa-vexa-gateway
kubectl -n vexa port-forward svc/vexa-vexa-gateway 8000:8000 &
curl -sf localhost:8000/health
```

## Local k3s smoke (no registry)

```bash
make -C meetings/shared/deploy/helm test     # static gate:helm — lint + render assertions, no cluster
make -C meetings/shared/deploy/helm smoke    # build 5 images → import into k3s containerd → S3 fixture → install → status
make -C meetings/shared/deploy/helm down     # uninstall + drop namespace
```

`smoke` installs with `values-test.yaml`, whose recordings go to the test-only S3 fixture in
[`tests/s3-fixture.yaml`](tests/s3-fixture.yaml); `make s3-fixture` starts it first.

`smoke` needs `sudo` (k3s writes a root-only kubeconfig at `/etc/rancher/k3s/k3s.yaml`) and a local
Docker to build the images. It proves the control plane stands up and `/health` is green.

## Configuration that matters

| Knob | Default | Notes |
|---|---|---|
| `global.imageTag` | `""` | Set to a pinned `YYMMDD-HHMM` tag — overrides every service tag (build-once). |
| `runtime.backend` | `k8s` | `k8s` spawns Pods via RBAC (real cloud); `docker` mounts the host socket (single-node only); `process` runs child processes. |
| `runtime.botSandbox.enabled` | `true` | Meeting bots (non-root) run under a Localhost seccomp profile that lets Chromium build its sandbox (user namespaces for the bot's container only); a `<release>-bot-seccomp` DaemonSet installs it on the nodes (`installer.enabled`; needs a namespace admitting `hostPath`). OpenShift: install it by MachineConfig or the Security Profiles Operator and allow it in the bots' SCC — see the chart README, *The meeting bots' browser sandbox*. |
| `secrets.*` | placeholders | `adminApiToken`, `internalApiSecret`, `transcriptionServiceToken`. `adminApiToken` is never a value published in this repository (its old default `CHANGE_ME` is refused); `nextauthSecret` takes 32+ bytes and never a published value; it, `adminApiToken`, `runtimeApiToken`, `redisPassword` and `mcpDelegationSecret` keep the release Secret's value when empty, or are generated at install. Or set `secrets.existingSecretName` (must carry `ADMIN_API_TOKEN` (never a published value: the services refuse to boot on one), `INTERNAL_API_SECRET`, `RUNTIME_API_TOKEN` (32+ bytes), `REDIS_PASSWORD` (32+ URL-safe characters, with the chart's redis), `TRANSCRIPTION_SERVICE_TOKEN`, `VEXA_MCP_DELEGATION_SECRET`, `NEXTAUTH_SECRET`). |
| `storage.s3.endpoint` / `bucket` / `existingSecret` | required | Your S3 bucket for recordings and a Secret with its key pair (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`). Optional: `region`, `forcePathStyle`, `caBundle`. No object store runs in the chart; `minio.enabled: true` is refused. |
| `diagnostics.captureSignal` | `"false"` | Whether bots tape their raw captured signal (audio, captions, speaker events) to your bucket under `signal/`. Off on Kubernetes; `"true"` turns it on, and an administrator can still change it per account or fleet-wide without a redeploy. Any value other than `"true"`/`"false"` stops the render. See [Captured-signal tapes](https://docs.vexa.ai/deployment-kubernetes#captured-signal-tapes-off-by-default). |
| `diagnostics.captureSignalMaxAgeDays` / `diagnostics.captureSignalPromotedMaxAgeDays` | `""` | Rendered as `SIGNAL_TAPE_MAX_AGE_DAYS` / `SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS` (meeting-api). A tape, or a promoted one, is deleted this many days after it was stored. Empty: only the size budget deletes. |
| `diagnostics.captureSignalKeepDays` / `diagnostics.captureSignalFaultDays` | `""` | Rendered as `SIGNAL_TAPE_KEEP_DAYS` / `SIGNAL_TAPE_FAULT_DAYS` (meeting-api). For how many days the size budget deletes no tape, and for how many the tape of a call that ended with a fault is marked to be kept. |
| `diagnostics.captureSignalNotice` | `""` | Rendered as `VEXA_CAPTURE_SIGNAL_NOTICE` (meeting-api). The sentence that tells a meeting about its tape: while it is set, only a recorded meeting whose `chat_notice` is posted before anything is heard is taped, and the sentence is added to that notice. |
| `diagnostics.captureSignalTerms` | `""` | Rendered as `VEXA_CAPTURE_SIGNAL_TERMS` (admin-api, meeting-api). The version of your terms an account must have accepted before its meetings are taped. |
| `postgres.enabled` / `redis.enabled` | `true` | Flip to `false` to use managed backing; then set `database.*` / `redisConfig.*` and a pre-existing `postgres.credentialsSecretName`. |
| `pgbouncer.enabled` | `false` | Transaction pooler for managed Postgres with a fixed slot budget. |
| `meetingApi.transcriptionLanguage` / `meetingApi.transcriptionAllowedLanguages` | `""` / `[]` | The deployment's default transcription language for bots whose request and person set none: one code (`de`) and/or the codes detection is restricted to (`[de, en]`). Rendered as `DEFAULT_TRANSCRIPTION_LANGUAGE` / `DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES` (comma-joined); meeting-api refuses to boot on a value it cannot use. See [Transcription language](https://docs.vexa.ai/how-to/transcription-language). |
| `dashboard.enabled` | `true` | The web UI. Set `dashboard.publicUrl` (sign-in links, OAuth callback) and `dashboard.publicApiUrl` (the gateway as the browser reaches it: the live transcript); add Google or Microsoft sign-in via `dashboard.extraEnv`, the mailed link via `dashboard.mail`. `allowRegistrations` (`false`) lets new people create accounts. |
| `ingress.enabled` | `false` | Fronts the **dashboard** by default; set `host`/`className`/`tls`. Add a rule for `gateway` too: the live transcript and API clients reach it. |
| `flows.apiUrl` | `""` | An external flows engine you run (`http://flows-api.flows.svc:8200`). The chart runs none. Set, admin-api and meeting-api publish their events to it, the MCP serves its tools, and the gateway opens its service door (`<release>-vexa-gateway-door:8002`) to it. Empty, every one of these is off. |
| `flows.existingSecret` / `flows.apiKey` | `""` | The engine's operator key `VEXA_FLOWS_API_KEY`: from a Secret you manage, or in values. With both empty it is read from `secrets.existingSecretName`; with no source the render is refused, and so is setting both. |
| `networkPolicy.flows.peers` | `[]` | The engine's Pods, as NetworkPolicy peers. Admitted to the service door, and reachable from the chart's Pods. Needed whenever `networkPolicy.enabled` is on. An engine that uses the bundled database also needs `networkPolicy.postgres.extraFrom`. |
| `agentWorkspaces.claim` | `""` | What became of the workspaces claim an earlier release made (`<release>-vexa-agent-workspaces`). Empty, the chart asks the cluster and keeps the claim. A render that cannot ask (`helm template`, GitOps) stops until this says `none` (there is no such claim) or `kept` (you annotated it `helm.sh/resource-policy=keep`). |
| `networkPolicy.enabled` | `true` | Renders the fences: ingress to meeting-api and the runtime (meeting-api only), and the egress of every spawned workload. The credential broker's own fence (meeting-api only) is `credentialBroker.networkPolicy.enabled`. `meetingApi.extraFrom` / `runtime.extraFrom` admit extra ingress sources. Inert without a CNI that enforces NetworkPolicy. |
| `networkPolicy.defaultDeny.enabled` | `true` | A namespace-wide default-deny in both directions, with explicit allows for the chart's Pods (`templates/network/namespace.yaml`). It also denies every Pod in the namespace that is not the chart's: **install Vexa in a namespace of its own**, or give those Pods their own policies. `networkPolicy.controlPlane.extraIngress` admits a scraper; `networkPolicy.controlPlane.egressExcept` keeps the control plane off the cloud metadata range (empty it if a Pod authenticates through the metadata server); `networkPolicy.postgres.extraFrom` adds callers of the bundled database. |
| `networkPolicy.workloads.bot.extraEgress` | `[]` | Spawned Pods take no inbound connection and reach only what a bot needs: meeting-api, redis, DNS and the internet. Add an in-cluster dependency the chart does not render (an STT, an S3) here, as NetworkPolicy egress rules. |
| `networkPolicy.workloads.privateCidrs.ipv4` / `.ipv6`, `networkPolicy.workloads.ipv6` | RFC 1918, CGNAT, link-local, loopback; ULA, link-local, loopback | The ranges a workload may not reach except through the rules above: Pod and Service networks, nodes and the cloud metadata endpoint sit in them. Add your cluster's ranges if they fall outside these. `ipv6: false` leaves out the IPv6 internet rule on a single-stack cluster. |
| `global.securityContext.deliver` | `true` | Whether the chart delivers a `securityContext` at all — pod-level and container-level, on every workload. Keep `true` on plain Kubernetes: PSA-restricted namespaces *validate* these fields and refuse a spec without them. Set **`false` on OpenShift**: `restricted-v2` *injects* them (random UID, `runAsNonRoot`, drop ALL, `RuntimeDefault`, `fsGroup`) and is more likely to reject a spec that supplies its own. |
| `meetingApi.retentionDays` | `""` | Rendered as `MEETING_RETENTION_DAYS` (meeting-api). A meeting's transcript, recordings and raw capture are erased this many days after it ended, those already older from the first sweep on. Empty: nothing is erased by age. See [Retention and legal hold](https://docs.vexa.ai/how-to/retention). |
| `meetingApi.meetingHostAllow` | `""` | Rendered as `VEXA_MEETING_HOST_ALLOW` (meeting-api). Exact host names and CIDRs of meeting servers inside your network a bot may join (an on-prem Jitsi). A host name listed here may also be given the room password when a Jitsi room is embedded from it in another site's page. Without an entry, a bot's meeting URL must resolve to public addresses and its browser may not navigate inside; loopback, link-local/cloud metadata and reserved ranges are never admitted, and an entry covering them refuses meeting-api's boot. Upgrade the bot image with meeting-api before setting it (an older bot refuses the invocation field it adds). |
| `calendar.internalFeedAllow` / `calendar.autoJoinBlock` | `""` / `""` | Rendered as `VEXA_CALENDAR_FEED_ALLOW` (admin-api and meeting-api) and `VEXA_AUTO_JOIN_BLOCK` (meeting-api). `internalFeedAllow`: exact host names and CIDRs a calendar (ICS) feed inside your network may be served from; loopback, link-local/cloud metadata and reserved ranges are never admitted, and an entry covering them refuses the services' boot. Calendar feeds only, never webhooks. `autoJoinBlock`: domains (with subdomains) and exact addresses the calendar auto-join never joins, for every account. See [Calendar sync → Enterprise settings](https://docs.vexa.ai/how-to/calendar-sync#enterprise-settings). |
| `meetingApi.readLog.enabled` / `.strict` / `.keepDays` | `false` / `false` / `""` | Rendered as `READ_LOG_ENABLED`, `READ_LOG_STRICT` and `READ_LOG_KEEP_DAYS` (meeting-api): write down who read which meeting, transcript or recording; refuse a read that cannot be written down; remove a row after so many days (empty: never). `secrets.readLogDatabaseUrl` is a database login that may only add rows. See [Read log](https://docs.vexa.ai/how-to/read-log). |

## Rendering with `helm template` (GitOps)

Values the chart generates (the runtime caller token, the dispatch signing key, the Redis and database
passwords, the sign-in secret, the delegation secret, the gateway's signing key and the credential
broker's keys) are kept across `helm upgrade` by reading the release's own Secrets. A tool that renders
with `helm template` cannot read them and generates new ones on every render, so each sync would change
them under running services. Supply each from a Secret you manage:

| Value | Secret it comes from |
|---|---|
| `secrets.existingSecretName` | the chart's shared Secret: besides `ADMIN_API_TOKEN`, `INTERNAL_API_SECRET` and `TRANSCRIPTION_SERVICE_TOKEN`, it carries `RUNTIME_API_TOKEN`, `REDIS_PASSWORD`, `NEXTAUTH_SECRET`, `VEXA_MCP_DELEGATION_SECRET` and, with `flows.apiUrl` set, `VEXA_FLOWS_SERVICE_KEY` (the external flows engine's one credential: it opens the gateway's service door, `gateway-door:8002`) |
| `credentialBroker.existingSecret` | the broker's `bots.key` and `store.key`; with `credentialBroker.routes: own` also `agent.key`, `human.key` and a key for each of `own.handOuts`. Losing `store.key` makes every saved sign-in unreadable |
| `identity.existingSecret` + `identity.publicKey` | the gateway's signing key as `signing-key.pem`, and its PEM public key in values (a render cannot derive it from a Secret it cannot read). Or `identity.signingKey` |
| `database.existingSecret` | keys `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`; the chart renders no credentials Secret and never rotates this one. Or `database.password` |
| `flows.existingSecret`, or `secrets.existingSecretName` with `flows.apiKey` empty | with `flows.apiUrl`: the engine's operator key `VEXA_FLOWS_API_KEY`, read by admin-api, meeting-api and the MCP. The chart does not generate it. Setting `flows.apiKey` and `flows.existingSecret` together is refused |
| `subjectTickets.<issuer>.existingSecret` + `.publicKey` | with `flows.apiUrl`, for `meetings` and `mail`: the ticket signing key as `signing-key.pem`, and its PEM public key in values. Or `subjectTickets.<issuer>.signingKey` |

## Known boundaries

- **Bot spawn** works on k8s (the bot's config arrives as one env var).
- **Bundled Postgres cannot run under an arbitrary UID — use an external database on OpenShift.**
  `postgres.image` is the official `postgres:17-alpine` (`values.yaml`), whose entrypoint runs
  `initdb` as the baked-in `postgres` user and needs a passwd entry for whatever UID it is given.
  OpenShift's `restricted-v2` SCC assigns a random per-namespace UID that exists in no
  `/etc/passwd`, so the bundled all-in-one Postgres does not start there. This is a known
  limitation of the convenience path, not of the chart: **set `postgres.enabled: false`** and
  point `database.*` at a managed/operator-run Postgres (CloudNativePG or the Crunchy operator
  in most OpenShift estates), with `postgres.credentialsSecretName` naming a pre-existing
  Secret; add `pgbouncer.enabled: true` if that database has a fixed connection budget.
  Swapping in a UID-agnostic image (bitnami / Red Hat `postgresql`) would also work and is
  deliberately **not** done here — changing the database image under existing installs is a
  data-durability decision, not a packaging one.
- **Do not add `fsGroup` (or `runAsUser` / `runAsGroup`) to get a volume writable on OpenShift.**
  The chart sets none of them anywhere, and that is deliberate: `restricted-v2` assigns an
  `fsGroup` from the namespace's own range and *rejects* any value outside it
  (`MustRunAsRange`), so a hand-set `fsGroup` turns a working install into an admission
  failure. Let admission supply it. Where a volume still comes up unwritable, the fix belongs
  in the image (a `HOME`/data dir writable by any UID) or in the storage class, never in a
  securityContext this chart delivers — see `global.securityContext.deliver` above.
- The `runtime` image bundles `kubectl` for the k8s backend; the docker/process backends ignore it.
- **`TRANSCRIPTION_MODEL` is not values-plumbed yet** (#522 ships the env on compose + Lite): to
  point k8s bots at a validating STT backend (Groq/vLLM), add the env to the meeting-api
  deployment via `extraEnv` for now; first-class `transcription.model` values plumbing is
  a declared follow-up.

## Contracts

This is a composition layer — it owns no service code and consumes none of the `*.v1` schemas
directly (each service vendors its own). It mirrors the [`meetings/shared/deploy/compose`](../compose/) env contract.

## Smoke probe — "is this install actually working?"

```bash
make probe SURFACE=helm          # from the repo root; port-forwards if GATEWAY_URL is unset
GATEWAY_URL=http://<node>:<nodePort> make probe SURFACE=helm   # drive a NodePort directly
```

The full-journey smoke (spawn → schedule → boot → join → transcribe → live-view → stop) plus a
one-shot `kubectl logs` sweep of every deployment. Mints its API key through the release secret's
`ADMIN_API_TOKEN` unless `VEXA_API_KEY` is given. See `meetings/shared/deploy/helm/probe.sh`.

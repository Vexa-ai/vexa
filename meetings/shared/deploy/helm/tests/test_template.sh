#!/usr/bin/env bash
# Render the v0.12 vexa chart (no cluster required) and assert the carved control plane is present:
# 5 service Deployments, the postgres StatefulSet, redis, runtime SA/Role/RoleBinding (k8s backend),
# and NO object store: recordings go to the operator's S3 (storage.s3), and
# the storage guards refuse a render without it. This is the gate:helm static proof.
set -euo pipefail

HELM_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CHART="$HELM_DIR/charts/vexa"

if ! command -v helm >/dev/null 2>&1; then
  echo "SKIP: helm not installed"; exit 0
fi

RENDER="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml")"

fail=0
# A PIPELINE'S READER READS TO THE END. Under `set -o pipefail` a reader that exits at its first match
# (`grep -q`, `head -1`, `grep -m1`) can close the pipe while the writer (a `helm template` render,
# a here-string through `grep -A1`) is still writing; the writer dies of SIGPIPE (141) and the row
# fails, or under `!` passes, on a loaded host. `has` is `grep -q` that reads all of its input.
has() { grep "$@" >/dev/null; }
# An external flows engine, named the way an operator names one.
FLOWS_URL="http://flows-api.flows.svc:8200"
FL=(--set flows.apiUrl="$FLOWS_URL" --set flows.existingSecret=flows-key --set "networkPolicy.flows.peers[0].podSelector.matchLabels.app=flows")
need() {  # need <count> <grep-pattern> <label>
  local want="$1" pat="$2" label="$3" got
  got="$(printf '%s\n' "$RENDER" | grep -cE "$pat" || true)"
  if [ "$got" -ge "$want" ]; then echo "  OK: $label ($got)"; else echo "  FAIL: $label — want >=$want got $got"; fail=1; fi
}

echo "=== gate:helm — template render assertions ==="
# 6 long-running services (+ dashboard) + redis = 7 Deployments
need 7 '^kind: Deployment'    "Deployments"
need 1 '^kind: StatefulSet'   "StatefulSets (postgres)"
need 8 '^kind: Service$'      "Services"
need 1 'name: vexa-vexa-dashboard' "dashboard present"
need 1 '^kind: ServiceAccount' "runtime ServiceAccount"
need 1 '^kind: Role$'         "runtime Role"
need 1 '^kind: RoleBinding'   "runtime RoleBinding"
need 1 '^kind: PersistentVolumeClaim' "PVCs (redis)"
need 1 'RUNTIME_BACKEND'      "runtime backend env"
need 1 'serviceAccountName: vexa-vexa-runtime' "runtime SA bound"
# The admin account (the only writer of _global) is designated on admin-api and nowhere else; the
# retired id list must never render again (one writer: identity).
need 1 'name: VEXA_ADMIN_ACCOUNT' "admin-api carries VEXA_ADMIN_ACCOUNT"
if grep -q 'VEXA_GLOBAL_ADMIN_SUBJECTS' <<< "$RENDER"; then
  echo "  FAIL: the retired VEXA_GLOBAL_ADMIN_SUBJECTS is rendered"; fail=1
else
  echo "  OK: VEXA_GLOBAL_ADMIN_SUBJECTS is not rendered"
fi
need 3 'name: MEETING_API_URL' "MEETING_API_URL set on gateway, admin-api AND meeting-api"
# A terminating meeting-api must stay alive until EndpointSlice/kube-proxy stops routing its IP.
# Without this drain, deleting co-located replicas produces immediate connection refusals even
# while another replica remains Ready.
need 1 'terminationGracePeriodSeconds: 30' "meeting-api termination budget rendered"
need 1 '^[[:space:]]+- "sleep 5"$' "meeting-api preStop endpoint-drain delay rendered"
# The schema's migrations path runs as a PreSync/pre-upgrade Job BEFORE any new admin-api or
# meeting-api pod starts, so both roll new-beside-old. It is admin-api's own convergence
# (`python -m admin_api.migrate`, additive) from the admin-api image — the meeting_api.database
# module the old Job called no longer exists.
MIG="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set migrations.enabled=true --show-only templates/identity/job-migrations.yaml)"
if grep -q 'admin_api.migrate' <<< "$MIG" && grep -q 'vexa-admin-api' <<< "$MIG" && ! grep -q 'meeting_api.database' <<< "$MIG" \
   && grep -q '"helm.sh/hook": pre-upgrade' <<< "$MIG"; then
  echo "  OK: migrations Job runs admin_api.migrate from the admin-api image, pre-upgrade"
else
  echo "  FAIL: migrations Job does not run admin_api.migrate from the admin-api image before the upgrade"; fail=1
fi
# #656: meeting-api MUST get ADMIN_API_URL or calendar sync no-ops and auto-join starts no bot.
# It rides the gateway env too; assert >=2 (gateway + meeting-api).
need 2 'name: ADMIN_API_URL'   "ADMIN_API_URL set on gateway AND meeting-api"
# #673: the runtime (backend=k8s) MUST carry its own scheduling constraints as env, or every SPAWNED
# bot Pod (a bare `kubectl run` Pod, not a Deployment child) strands Pending on an all-tainted
# pool and the meeting silently fails. Durable seam-guard so a refactor can't drop it again.
need 1 'name: RUNTIME_K8S_TOLERATIONS'   "runtime carries spawn-Pod tolerations env"
need 1 'name: RUNTIME_K8S_NODE_SELECTOR' "runtime carries spawn-Pod nodeSelector env"


# #673: with global scheduling set, the runtime env must carry the SERIALIZED JSON values (not just
# the keys) — proof the seam actually threads global.tolerations/nodeSelector to the spawn backend.
RENDER_SCHED="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set-json 'global.tolerations=[{"key":"vexa.ai/pool","operator":"Equal","value":"main","effect":"NoSchedule"}]' \
  --set-json 'global.nodeSelector={"vexa.ai/pool":"main"}')"
# toJson sorts keys, so the toleration serializes as effect,key,operator,value — assert the
# distinctive tokens are present on the value line (order-independent), not the empty "[]".
tol_line="$(grep -A1 'name: RUNTIME_K8S_TOLERATIONS' <<< "$RENDER_SCHED" | grep 'value:')"
if grep -q 'NoSchedule' <<< "$tol_line" && grep -q 'vexa.ai/pool' <<< "$tol_line"; then
  echo "  OK: runtime RUNTIME_K8S_TOLERATIONS carries global.tolerations JSON"
else
  echo "  FAIL: runtime RUNTIME_K8S_TOLERATIONS missing the global.tolerations JSON"; fail=1
fi
sel_line="$(grep -A1 'name: RUNTIME_K8S_NODE_SELECTOR' <<< "$RENDER_SCHED" | grep 'value:')"
if grep -q 'vexa.ai/pool' <<< "$sel_line" && grep -q 'main' <<< "$sel_line"; then
  echo "  OK: runtime RUNTIME_K8S_NODE_SELECTOR carries global.nodeSelector JSON"
else
  echo "  FAIL: runtime RUNTIME_K8S_NODE_SELECTOR missing the global.nodeSelector JSON"; fail=1
fi

# Placement for SPAWNED Pods (runtime.workloadScheduling → RUNTIME_K8S_BOT_*;
# the runtime validates them at boot). Default: every key rendered and
# empty, so the runtime adds nothing to a Pod. Set: the JSON on those keys only, the
# runtime-wide RUNTIME_K8S_* untouched, and nothing of it on the chart's own Pods.
envval() { grep -A1 -E "name: $1\$" <<< "$2" | grep 'value:' | sed -E 's/^[[:space:]]*value: //'; }
placement_ok=1
for class in BOT; do
  for pair in 'NODE_SELECTOR="{}"' 'TOLERATIONS="[]"' 'PRIORITY_CLASS_NAME=""' 'IMAGE_PULL_SECRETS="[]"' 'SCHEDULER_NAME=""'; do
    key="RUNTIME_K8S_${class}_${pair%%=*}"; want="${pair#*=}"
    got="$(envval "$key" "$RENDER")"
    if [ "$got" != "$want" ]; then echo "  FAIL: $key default — want $want got '${got}'"; placement_ok=0; fi
  done
done
[ "$placement_ok" -eq 1 ] && echo "  OK: placement keys render empty by default (5)" || fail=1
RENDER_PLACE="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set-json 'global.nodeSelector={"vexa.ai/pool":"main"}' \
  --set-json 'runtime.workloadScheduling.meetingBot={"nodeSelector":{"vexa.ai/pool":"stealth"},"tolerations":[{"key":"vexa.ai/pool","operator":"Equal","value":"stealth","effect":"NoSchedule"}],"priorityClassName":"vexa-stealth","imagePullSecrets":["regcred"],"schedulerName":"vexa-packing"}')"
place_ok=1
check_place() {  # check_place <key> <expected value line>
  local got; got="$(envval "$1" "$RENDER_PLACE")"
  if [ "$got" != "$2" ]; then echo "  FAIL: $1 — want $2 got '${got}'"; place_ok=0; fi
}
check_place RUNTIME_K8S_BOT_NODE_SELECTOR '"{\"vexa.ai/pool\":\"stealth\"}"'
check_place RUNTIME_K8S_BOT_TOLERATIONS '"[{\"effect\":\"NoSchedule\",\"key\":\"vexa.ai/pool\",\"operator\":\"Equal\",\"value\":\"stealth\"}]"'
check_place RUNTIME_K8S_BOT_PRIORITY_CLASS_NAME '"vexa-stealth"'
check_place RUNTIME_K8S_BOT_IMAGE_PULL_SECRETS '"[\"regcred\"]"'
check_place RUNTIME_K8S_BOT_SCHEDULER_NAME '"vexa-packing"'
check_place RUNTIME_K8S_NODE_SELECTOR '"{\"vexa.ai/pool\":\"main\"}"'
if grep -qE '^[[:space:]]+priorityClassName: |regcred|vexa-packing' <<< "$(grep -vE '^[[:space:]]+value: ' <<< "$RENDER_PLACE")"; then
  echo "  FAIL: placement leaked onto the chart's own Pods"; place_ok=0
fi
[ "$place_ok" -eq 1 ] && echo "  OK: placement reaches its own keys only, as JSON" || fail=1

# Spawned-Pod hardening and identity (RT5-1/6/7): a bot keeps the profile's capabilities unless
# the operator sets a list ([] keeps none, the OpenShift setting); broad tolerations stay refused
# unless opted in; the runtime names its release so adoption never crosses releases.
hard_ok=1
check_hard() {  # check_hard <render> <key> <expected value line>
  local got; got="$(envval "$2" "$1")"
  if [ "$got" != "$3" ]; then echo "  FAIL: $2 — want $3 got '${got}'"; hard_ok=0; fi
}
check_hard "$RENDER" RUNTIME_K8S_BOT_CAPABILITIES '""'
check_hard "$RENDER" RUNTIME_K8S_ALLOW_BROAD_TOLERATIONS '"false"'
check_hard "$RENDER" RUNTIME_K8S_INSTANCE '"vexa"'
RENDER_HARD="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set-json 'runtime.workloadScheduling.meetingBot.capabilities=["KILL"]' \
  --set runtime.workloadScheduling.allowBroadTolerations=true)"
check_hard "$RENDER_HARD" RUNTIME_K8S_BOT_CAPABILITIES '"[\"KILL\"]"'
check_hard "$RENDER_HARD" RUNTIME_K8S_ALLOW_BROAD_TOLERATIONS '"true"'
[ "$hard_ok" -eq 1 ] && echo "  OK: spawned-Pod capabilities, broad-toleration opt-in and the release instance render" || fail=1

# Meeting bots' Chromium sandbox (runtime.botSandbox): bot Pods name the Localhost profile that
# allows user namespaces for their container only, and a DaemonSet installs it on the nodes from
# the runtime image — root only to write the kubelet's directory: no capability, no escalation, a
# read-only root filesystem, no API token. Off: RuntimeDefault, no DaemonSet. Installer off (the
# OpenShift / Security Profiles Operator route): the named path, no DaemonSet. A path that leaves
# the kubelet's seccomp root does not render.
sb_ok=1
check_sb() { local got; got="$(envval "$2" "$1")"; [ "$got" = "$3" ] || { echo "  FAIL: $2 — want $3 got '${got}'"; sb_ok=0; }; }
DS="$(awk 'BEGIN{RS="\n---\n"} /kind: DaemonSet/ && /component: bot-seccomp/' <<< "$RENDER")"
check_sb "$RENDER" RUNTIME_K8S_BOT_SECCOMP_PROFILE '"vexa/seccomp-userns.json"'
for want in 'automountServiceAccountToken: false' 'runAsUser: 0' 'allowPrivilegeEscalation: false' \
            'readOnlyRootFilesystem: true' 'drop: \["ALL"\]' 'path: "/var/lib/kubelet/seccomp"' \
            'type: DirectoryOrCreate' 'cp /app/vexa_runtime/backends/process/seccomp-userns.json' \
            'dest="/host-seccomp/vexa/seccomp-userns.json"' 'image: "vexaai/vexa-runtime:'; do
  grep -qE -- "$want" <<< "$DS" || { echo "  FAIL: bot-seccomp DaemonSet lacks: $want"; sb_ok=0; }
done
grep -qE 'privileged: true|hostNetwork|hostPID|add:' <<< "$DS" && { echo "  FAIL: bot-seccomp DaemonSet is privileged"; sb_ok=0; }
RENDER_SB_OFF="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.botSandbox.enabled=false)"
check_sb "$RENDER_SB_OFF" RUNTIME_K8S_BOT_SECCOMP_PROFILE '""'
grep -q 'component: bot-seccomp' <<< "$RENDER_SB_OFF" && { echo "  FAIL: a DaemonSet with the sandbox off"; sb_ok=0; }
RENDER_SB_SPO="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set runtime.botSandbox.installer.enabled=false --set runtime.botSandbox.localhostProfile=operator/vexa/bot-userns.json)"
check_sb "$RENDER_SB_SPO" RUNTIME_K8S_BOT_SECCOMP_PROFILE '"operator/vexa/bot-userns.json"'
grep -q 'component: bot-seccomp' <<< "$RENDER_SB_SPO" && { echo "  FAIL: a DaemonSet with the installer off"; sb_ok=0; }
grep -q 'component: bot-seccomp' <<< "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.backend=docker)" \
  && { echo "  FAIL: a DaemonSet on the docker backend"; sb_ok=0; }
if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.botSandbox.localhostProfile=../etc/x.json >/dev/null 2>&1; then
  echo "  FAIL: a profile path outside the kubelet's seccomp root rendered"; sb_ok=0
fi
[ "$sb_ok" -eq 1 ] && echo "  OK: bot Pods name the user-namespace profile; its installer is unprivileged but root; off and SPO routes render none" || fail=1

# #770: pod topology spread. Empty default (values-test sets nothing) must render NOTHING — the
# field is optional, so a no-spread chart is byte-identical to a chart without it (single-node /
# k3s installs keep working). This is the red→green control direction: nothing here, everything
# once a constraint is set.
if grep -qE 'topologySpreadConstraints:' <<< "$RENDER"; then
  echo "  FAIL: topologySpreadConstraints rendered with empty default (should render nothing)"; fail=1
else
  echo "  OK: no topologySpreadConstraints when unset (empty default renders nothing)"
fi
# A global constraint must land on EVERY component Deployment with THAT component's own selector
# injected (labelSelector omitted by the user → chart fills it). 5 Deployments carry the field
# (gateway, admin-api, meeting-api, runtime, dashboard), each with its own component
# label under matchLabels.
RENDER_TSC="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set-json 'global.topologySpreadConstraints=[{"maxSkew":1,"topologyKey":"kubernetes.io/hostname","whenUnsatisfiable":"ScheduleAnyway"}]')"
tsc_count="$(grep -cE '^      topologySpreadConstraints:' <<< "$RENDER_TSC" || true)"
if [ "$tsc_count" -ge 5 ]; then
  echo "  OK: global topologySpreadConstraints on all 5 component Deployments ($tsc_count)"
else
  echo "  FAIL: global topologySpreadConstraints — want >=5 Deployments got $tsc_count"; fail=1
fi
# Each component's OWN selector injected — assert the gateway and meeting-api component labels both
# appear inside an injected topology-spread matchLabels (they'd be absent if the selector weren't
# component-specific).
for comp in gateway meeting-api runtime; do
  if grep -A6 'topologySpreadConstraints:' <<< "$RENDER_TSC" | has -E "app.kubernetes.io/component: ${comp}\$"; then
    echo "  OK: topology spread injects ${comp}'s own selector"
  else
    echo "  FAIL: topology spread missing injected selector for ${comp}"; fail=1
  fi
done
# Per-component override wins over the global default: gateway asks for a zone key, meeting-api
# keeps the global hostname key.
RENDER_TSC_OV="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set-json 'global.topologySpreadConstraints=[{"maxSkew":1,"topologyKey":"kubernetes.io/hostname","whenUnsatisfiable":"ScheduleAnyway"}]' \
  --set-json 'gateway.topologySpreadConstraints=[{"maxSkew":2,"topologyKey":"topology.kubernetes.io/zone","whenUnsatisfiable":"DoNotSchedule"}]')"
gw_block="$(awk '/gateway\/deployment.yaml/{f=1} f&&/topologySpreadConstraints:/{p=1} p{print} /^---/{if(p)exit}' <<< "$RENDER_TSC_OV")"
if grep -q 'topology.kubernetes.io/zone' <<< "$gw_block" && grep -q 'maxSkew: 2' <<< "$gw_block"; then
  echo "  OK: per-component topologySpreadConstraints override wins on gateway"
else
  echo "  FAIL: gateway per-component topologySpreadConstraints override did not win"; fail=1
fi

# Every Deployment but redis (one ReadWriteOnce volume) and the credential broker keeps the zero-downtime
# RollingUpdate: gateway, admin-api, meeting-api, runtime, dashboard, mcp.
roll_count="$(grep -cE '^    type: RollingUpdate' <<< "$RENDER" || true)"
if [ "$roll_count" -eq 6 ]; then
  echo "  OK: 6 non-PVC Deployments keep RollingUpdate"
else
  echo "  FAIL: expected 6 RollingUpdate Deployments, got $roll_count"; fail=1
fi
# The dashboard is the web UI: on by default, from the release's image set.
RENDER_DASH="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set global.imageTag=vPINNED --set dashboard.mail.smtpHost=relay.corp.example --set dashboard.publicUrl=https://app.example.test \
  --show-only templates/dashboard/deployment.yaml)"
if grep -q 'image: "vexaai/vexa-dashboard:vPINNED"' <<< "$RENDER_DASH"; then
  echo "  OK: the dashboard image follows global.imageTag"
else echo "  FAIL: the dashboard image does not follow global.imageTag"; fail=1; fi
if grep -A1 'name: SMTP_HOST$' <<< "$RENDER_DASH" | has 'value: "relay.corp.example"' \
   && grep -A1 'name: NEXTAUTH_URL$' <<< "$RENDER_DASH" | has 'value: "https://app.example.test"' \
   && grep -A1 'name: ALLOW_REGISTRATIONS$' <<< "$RENDER_DASH" | has 'value: "false"'; then
  echo "  OK: the dashboard gets the mail relay and its public URL, and registrations are closed by default"
else echo "  FAIL: dashboard mail, public URL or registration wiring"; fail=1; fi
dash_proxies() { helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" \
  --show-only templates/dashboard/deployment.yaml | grep -A1 'name: DASHBOARD_TRUSTED_PROXIES$' | sed -n 's/.*value: //p'; }
if [ "$(dash_proxies)" = '"10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7"' ] \
   && [ "$(dash_proxies --set dashboard.service.type=LoadBalancer)" = '""' ] \
   && [ "$(dash_proxies --set dashboard.trustedProxies=203.0.113.7)" = '"203.0.113.7"' ]; then
  echo "  OK: the dashboard believes the ingress about the client behind a ClusterIP Service, else only the proxies you name"
else echo "  FAIL: dashboard trusted proxies"; fail=1; fi

# #1783 — calls: the LiveKit server is OPT-IN (absent by default, so the counts above never grow by
# it); enabled, it renders its Deployment + Service, meeting-api gets the LIVEKIT_* env, and the
# release Secret carries a generated LIVEKIT_API_SECRET.
if grep -q 'app.kubernetes.io/component: livekit' <<< "$RENDER"; then
  echo "  FAIL: livekit rendered in the DEFAULT (disabled) state"; fail=1
else
  echo "  OK: livekit absent by default (calls are opt-in)"
fi
RENDER_LK="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set livekit.enabled=true --set livekit.url=wss://calls.example.test)"
lk_count="$(grep -c 'app.kubernetes.io/component: livekit' <<< "$RENDER_LK" || true)"
if [ "$lk_count" -ge 3 ] && grep -q 'value: "ws://vexa-vexa-livekit:7880"' <<< "$RENDER_LK" \
   && grep -q 'LIVEKIT_API_SECRET: "' <<< "$RENDER_LK"; then
  echo "  OK: livekit.enabled=true renders the server, its Service, the services' env and the secret"
else
  echo "  FAIL: livekit.enabled=true did not render server + Service + env + secret ($lk_count labels)"; fail=1
fi
# The LiveKit pod runs unprivileged (non-root, no privilege escalation, every capability dropped),
# and its signalling port binds the pod's own address, not every interface of the node.
LK_DEP="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set livekit.enabled=true --set livekit.url=wss://calls.example.test \
  --show-only templates/livekit/deployment.yaml)"
if grep -q 'runAsNonRoot: true' <<< "$LK_DEP" && grep -q 'allowPrivilegeEscalation: false' <<< "$LK_DEP" \
   && grep -qE '^\s+- ALL$' <<< "$LK_DEP" && grep -q 'fieldPath: status.podIP' <<< "$LK_DEP" \
   && grep -q 'bind_addresses: \["\$(POD_IP)"\]' <<< "$LK_DEP"; then
  echo "  OK: livekit runs non-root with every capability dropped, signalling on the pod IP"
else
  echo "  FAIL: livekit Deployment lacks the non-root/drop-ALL context or the pod-IP signalling bind"; fail=1
fi
LK_BIND="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set livekit.enabled=true --set livekit.url=wss://calls.example.test \
  --set 'livekit.bindAddresses={127.0.0.1}' --show-only templates/livekit/deployment.yaml)"
if grep -q 'bind_addresses: \["127.0.0.1"\]' <<< "$LK_BIND"; then
  echo "  OK: livekit.bindAddresses overrides the signalling bind"
else
  echo "  FAIL: livekit.bindAddresses did not reach the server config"; fail=1
fi
# The relay may reach the server's own address, and no other private one.
LK_NODE="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set livekit.enabled=true \
  --set livekit.url=wss://calls.example.test --set livekit.nodeIp=10.1.2.3 --show-only templates/livekit/deployment.yaml)"
if ! grep -q 'allow_restricted' <<< "$LK_DEP" && grep -qF 'allow_restricted_peer_cidrs: ["10.1.2.3/32"]' <<< "$LK_NODE"; then
  echo "  OK: the livekit relay is allowed the node's own address only"
else
  echo "  FAIL: the livekit relay's allowed addresses did not render as expected"; fail=1
fi
if ! grep -q 'stun_servers' <<< "$LK_DEP" \
   && helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set livekit.enabled=true --set livekit.url=wss://calls.example.test \
        --set livekit.useExternalIp=false --set livekit.nodeIp=10.1.2.3 --show-only templates/livekit/deployment.yaml | grep -qF 'stun_servers: ["10.1.2.3:3478"]'; then
  echo "  OK: with no outside address to learn, livekit names no public STUN server"
else
  echo "  FAIL: livekit's STUN servers did not render as expected"; fail=1
fi
# TURN over TLS is off by default; on, it renders the TLS port, the certificate paths and the Secret
# mount, and it refuses to render without a domain and a Secret, or on a privileged port.
LK_TLS_ARGS=(--set livekit.enabled=true --set livekit.url=wss://calls.example.test --set livekit.turn.enabled=true
  --set livekit.turn.domain=turn.example.test --set livekit.turn.tlsPort=5349 --set livekit.turn.tlsSecretName=turn-tls)
LK_TLS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${LK_TLS_ARGS[@]}" \
  --show-only templates/livekit/deployment.yaml)"
if ! grep -q 'tls_port' <<< "$LK_DEP" && grep -q 'tls_port: 5349' <<< "$LK_TLS" \
   && grep -q 'cert_file: /etc/livekit/turn/tls.crt' <<< "$LK_TLS" && grep -q 'secretName: turn-tls' <<< "$LK_TLS"; then
  echo "  OK: livekit TURN over TLS is off by default and renders port, certificate and Secret when on"
else
  echo "  FAIL: livekit TURN over TLS did not render as expected"; fail=1
fi
if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${LK_TLS_ARGS[@]}" \
     --set livekit.turn.tlsSecretName= >/dev/null 2>&1 \
   || helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${LK_TLS_ARGS[@]}" \
     --set livekit.turn.tlsPort=443 >/dev/null 2>&1; then
  echo "  FAIL: livekit TURN over TLS rendered without a Secret, or on port 443"; fail=1
else
  echo "  OK: livekit TURN over TLS refuses a missing Secret and a privileged port"
fi
if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set livekit.enabled=true >/dev/null 2>&1; then
  echo "  FAIL: livekit.enabled=true without livekit.url rendered"; fail=1
else
  echo "  OK: livekit.enabled=true without livekit.url is refused"
fi

# #900 — the migrations Job must follow global.imageTag (it runs release code against the
# schema; a rolling-v012 image on a pinned deploy is a schema/code skew): global.imageTag MUST win over the meetingApi/migrations fallback tag.
MIG_IMG="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set migrations.enabled=true --set global.imageTag=vMIGRATE \
  --show-only templates/identity/job-migrations.yaml | grep -E '^\s+image:')"
if grep -qE ':vMIGRATE"?$' <<< "$MIG_IMG"; then
  echo "  OK: migrations Job honors global.imageTag (pinned release image)"
else
  echo "  FAIL: migrations Job ignored global.imageTag — schema/code skew risk (#900): $MIG_IMG"; fail=1
fi

# With no tag set anywhere, every image defaults to the chart's own release, v<appVersion> — an
# immutable tag. A moving pointer (v012, latest) must never be the default an install pulls.
RELEASE_TAG="v$(awk -F'"' '/^appVersion:/ {print $2}' "$CHART/Chart.yaml")"
DEFAULT_RENDER="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" 2>&1)"
if grep -nE 'vexaai/vexa-[a-z-]+:(v012|latest)"?$' <<< "$DEFAULT_RENDER"; then
  echo "  FAIL: an image defaults to a moving tag (above)"; fail=1
else
  echo "  OK: no image defaults to a moving tag (v012, latest)"
fi
if [ "$(grep -cE "vexaai/vexa-[a-z-]+:${RELEASE_TAG//./\\.}\"?$" <<< "$DEFAULT_RENDER")" -ge 9 ]; then
  echo "  OK: the unpinned render pulls the chart's release tag"
else
  echo "  FAIL: the unpinned render does not pull $RELEASE_TAG"; fail=1
fi

# ── storage.s3 — recordings in the operator's own S3; the built-in MinIO is gone ─────────────────
# The chart runs no object store: no MinIO workload, Service, PVC template, bucket Job or image in
# the render, and no StatefulSet beyond postgres (asserted exactly, not >=).
exact() {  # exact <count> <grep-pattern> <label> [render]
  local want="$1" pat="$2" label="$3" got
  got="$(printf '%s\n' "${4:-$RENDER}" | grep -cE "$pat" || true)"
  if [ "$got" -eq "$want" ]; then echo "  OK: $label ($got)"; else echo "  FAIL: $label — want $want got $got"; fail=1; fi
}
exact 0 'component: minio' "no MinIO workload, Service or Job (component: minio)"
exact 0 'image: .*(minio|/mc[:@])' "no MinIO server or client image"
exact 0 'vexa-vexa-minio' "nothing addresses the old MinIO Service"
exact 0 'minio-init' "no bucket-init Job"
exact 1 '^kind: StatefulSet' "exactly one StatefulSet (postgres)"
exact 0 '^kind: Job' "no Job in the default render (the bucket-init Job is gone)"
# meeting-api's storage env comes from storage.s3, VALUE-level (values-test points at the fixture).
MA="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/meeting-api/deployment.yaml)"
for kv in 'S3_ENDPOINT|value: "http://s3-fixture:7070"' 'MINIO_ENDPOINT|value: "http://s3-fixture:7070"' \
          'MINIO_BUCKET|value: "vexa-recordings"' 'MINIO_SECURE|value: "false"' \
          'STORAGE_BACKEND|value: "s3"' 'AWS_CONFIG_FILE|value: /etc/vexa/s3/config'; do
  k="${kv%%|*}"; v="${kv##*|}"
  if grep -A1 "name: $k\$" <<< "$MA" | has -F "$v"; then echo "  OK: meeting-api $k = ${v#value: }"
  else echo "  FAIL: meeting-api $k is not ${v#value: }"; fail=1; fi
done
# Credentials only by secretKeyRef on storage.s3.existingSecret — never a literal value. Both name
# pairs (S3_* and the MINIO_* keys the /health object_storage row is declared on) read the Secret.
for k in S3_ACCESS_KEY MINIO_ACCESS_KEY; do
  if grep -A5 "name: $k\$" <<< "$MA" | tr -d '\n' | has -E 'secretKeyRef:[[:space:]]+name: "s3-fixture-credentials"[[:space:]]+key: "AWS_ACCESS_KEY_ID"'; then
    echo "  OK: $k from secretKeyRef s3-fixture-credentials/AWS_ACCESS_KEY_ID"
  else echo "  FAIL: $k is not read from the storage.s3 Secret"; fail=1; fi
done
for k in S3_SECRET_KEY MINIO_SECRET_KEY; do
  if grep -A5 "name: $k\$" <<< "$MA" | tr -d '\n' | has -E 'secretKeyRef:[[:space:]]+name: "s3-fixture-credentials"[[:space:]]+key: "AWS_SECRET_ACCESS_KEY"'; then
    echo "  OK: $k from secretKeyRef s3-fixture-credentials/AWS_SECRET_ACCESS_KEY"
  else echo "  FAIL: $k is not read from the storage.s3 Secret"; fail=1; fi
done
if grep -A1 -E 'name: (S3|MINIO)_(ACCESS|SECRET)_KEY$' <<< "$MA" | has 'value:'; then
  echo "  FAIL: a storage credential is rendered as a literal value"; fail=1
else echo "  OK: no storage credential rendered as a literal value"; fi
# storage.backend=azure: recordings go to storage.azure, by a Secret or by the Pod's workload identity;
# storage.s3 is then optional, and an incomplete or unknown choice refuses to render.
AZ=(--set storage.backend=azure --set storage.azure.container=tapes)
NO_S3=(--set storage.s3.endpoint= --set storage.s3.bucket= --set storage.s3.existingSecret=)
AZ_ID="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${AZ[@]}" "${NO_S3[@]}" \
  --set storage.azure.accountUrl=https://acct.blob.core.windows.net --set meetingApi.serviceAccountName=vexa-recordings \
  --set-string 'meetingApi.podLabels.azure\.workload\.identity/use=true' --show-only templates/meeting-api/deployment.yaml)"
if grep -A1 'name: STORAGE_BACKEND$' <<< "$AZ_ID" | has 'value: "azure"' \
   && grep -A1 'name: AZURE_STORAGE_CONTAINER$' <<< "$AZ_ID" | has 'value: "tapes"' \
   && grep -A1 'name: AZURE_STORAGE_ACCOUNT_URL$' <<< "$AZ_ID" | has 'value: "https://acct.blob.core.windows.net"' \
   && has 'serviceAccountName: "vexa-recordings"' <<< "$AZ_ID" && has 'azure.workload.identity/use: "true"' <<< "$AZ_ID" \
   && ! has -E 'name: (S3|MINIO)_' <<< "$AZ_ID"; then
  echo "  OK: storage.backend=azure renders with a workload identity and no storage.s3"
else echo "  FAIL: storage.backend=azure with a workload identity is not wired"; fail=1; fi
AZ_KEY="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${AZ[@]}" \
  --set storage.azure.existingSecret=vexa-azure --show-only templates/meeting-api/deployment.yaml)"
if grep -A5 'name: AZURE_STORAGE_CONNECTION_STRING$' <<< "$AZ_KEY" | tr -d '\n' | has -E 'secretKeyRef:[[:space:]]+name: "vexa-azure"' \
   && has 'name: MINIO_BUCKET' <<< "$AZ_KEY"; then
  echo "  OK: storage.azure.existingSecret is read by secretKeyRef, beside storage.s3"
else echo "  FAIL: storage.azure.existingSecret is not wired"; fail=1; fi
refuses() {  # refuses <expected message> <label> [helm flags]
  local want="$1" label="$2" out; shift 2
  if out="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" 2>&1)"; then
    echo "  FAIL: rendering accepts $label"; fail=1
  elif has -F "$want" <<< "$out"; then echo "  OK: rendering refuses $label"
  else echo "  FAIL: $label is refused without naming the fix"; fail=1; fi
}
refuses 'storage.backend must be' "an unknown storage.backend" --set storage.backend=azur
refuses 'needs storage.gcs.bucket' "gcs without a bucket" --set storage.backend=gcs
refuses 'needs storage.azure.container' "azure without a container" --set storage.backend=azure
refuses 'needs one of storage.azure.existingSecret' "azure without a way in" "${AZ[@]}"
refuses 'storage.s3 is incomplete' "photos without the S3 store they live in" "${AZ[@]}" "${NO_S3[@]}" \
  --set storage.azure.accountUrl=https://acct.blob.core.windows.net --set adminApi.photos.existingSecret=p
for store in "azure --set storage.azure.container=tapes --set storage.azure.accountUrl=https://acct.blob.core.windows.net" \
             "gcs --set storage.gcs.bucket=tapes"; do
  # shellcheck disable=SC2086  # the flags are words
  refuses 'meetingApi.botAuthenticated needs storage.s3' "authenticated bots on ${store%% *} without the S3 store their sessions live in" \
    "${NO_S3[@]}" --set-string meetingApi.botAuthenticated=true --set storage.backend=$store
done
GCS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${NO_S3[@]}" --set storage.backend=gcs \
  --set storage.gcs.bucket=tapes --set meetingApi.serviceAccountName=vexa-recordings --show-only templates/meeting-api/deployment.yaml)"
if grep -A1 'name: STORAGE_BACKEND$' <<< "$GCS" | has 'value: "gcs"' \
   && grep -A1 'name: GCS_BUCKET$' <<< "$GCS" | has 'value: "tapes"' \
   && has 'serviceAccountName: "vexa-recordings"' <<< "$GCS" && ! has -E 'name: (S3|MINIO|AZURE_STORAGE)_' <<< "$GCS"; then
  echo "  OK: storage.backend=gcs renders with a service account and no storage.s3"
else echo "  FAIL: storage.backend=gcs is not wired"; fail=1; fi
# People's photos: admin-api signs with its OWN key (adminApi.photos.existingSecret), never the
# recordings key and never a root pair. Unset ⇒ no photos and no storage credential on admin-api;
# named ⇒ only that Secret; the recordings key Secret named there is refused at render.
AD_OFF="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/identity/deployment.yaml)"
if ! grep -qE 'name: (S3|MINIO|VEXA_PHOTOS_S3|ROOT)_(ACCESS|SECRET)_KEY$' <<< "$AD_OFF" && ! grep -q 's3-fixture-credentials' <<< "$AD_OFF"; then
  echo "  OK: admin-api holds no storage credential when no photos key is named"
else echo "  FAIL: admin-api holds a storage credential without adminApi.photos.existingSecret"; fail=1; fi
AD_ON="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set adminApi.photos.existingSecret=vexa-photos-s3 --show-only templates/identity/deployment.yaml)"
if grep -A5 'name: VEXA_PHOTOS_S3_ACCESS_KEY$' <<< "$AD_ON" | tr -d '\n' | has -E 'secretKeyRef:[[:space:]]+name: "vexa-photos-s3"[[:space:]]+key: "AWS_ACCESS_KEY_ID"' \
   && grep -A5 'name: VEXA_PHOTOS_S3_SECRET_KEY$' <<< "$AD_ON" | tr -d '\n' | has -E 'secretKeyRef:[[:space:]]+name: "vexa-photos-s3"[[:space:]]+key: "AWS_SECRET_ACCESS_KEY"' \
   && grep -A1 'name: MINIO_BUCKET$' <<< "$AD_ON" | has -F 'value: "vexa-recordings"' \
   && ! grep -qE 'name: (S3|MINIO|ROOT)_(ACCESS|SECRET)_KEY$' <<< "$AD_ON" && ! grep -q 's3-fixture-credentials' <<< "$AD_ON"; then
  echo "  OK: admin-api reads its photos key from adminApi.photos.existingSecret, in the recordings bucket, and no recordings or root key"
else echo "  FAIL: admin-api's photos wiring is not its own key"; fail=1; fi
if ! helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set adminApi.photos.existingSecret=s3-fixture-credentials >/dev/null 2>&1; then
  echo "  OK: rendering refuses the recordings key Secret as admin-api's photos key"
else echo "  FAIL: adminApi.photos.existingSecret may name the recordings key"; fail=1; fi
# The boto3 shared-config file: path-style by default, virtual when forcePathStyle=false, and a CA
# bundle only when one is named (ConfigMap or Secret, mounted read-only at the path it names).
CM="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/meeting-api/configmap-s3-client.yaml)"
if grep -q 'addressing_style = path' <<< "$CM" && grep -q 'region = us-east-1' <<< "$CM" && ! grep -q ca_bundle <<< "$CM"; then
  echo "  OK: S3 client config defaults (path-style, us-east-1, system CAs)"
else echo "  FAIL: S3 client config defaults wrong"; fail=1; fi
CMV="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set storage.s3.forcePathStyle=false \
  --set storage.s3.region=eu-central-1 --show-only templates/meeting-api/configmap-s3-client.yaml)"
if grep -q 'addressing_style = virtual' <<< "$CMV" && grep -q 'region = eu-central-1' <<< "$CMV"; then
  echo "  OK: forcePathStyle=false → virtual-hosted; region threads through"
else echo "  FAIL: forcePathStyle=false / region not honored"; fail=1; fi
CA="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set storage.s3.caBundle.configMapName=corp-ca \
  --set storage.s3.caBundle.key=ca-bundle.crt)"
if grep -q 'ca_bundle = /etc/vexa/s3-ca/ca.crt' <<< "$CA" && grep -A6 'name: s3-ca$' <<< "$CA" | has 'name: "corp-ca"' \
   && grep -q 'key: "ca-bundle.crt"' <<< "$CA" && grep -q 'mountPath: /etc/vexa/s3-ca' <<< "$CA"; then
  echo "  OK: caBundle.configMapName mounts the bundle and names it in the client config"
else echo "  FAIL: caBundle.configMapName not wired"; fail=1; fi
CAS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set storage.s3.caBundle.secretName=corp-ca \
  --show-only templates/meeting-api/deployment.yaml)"
if grep -A3 'name: s3-ca$' <<< "$CAS" | has 'secretName: "corp-ca"'; then
  echo "  OK: caBundle.secretName mounts the bundle from a Secret"
else echo "  FAIL: caBundle.secretName not wired"; fail=1; fi
# A pinned MinIO-era values shape with MinIO OFF (the enterprise kit's rehearsal values) renders.
if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set minio.enabled=false >/dev/null 2>&1; then
  echo "  OK: minio.enabled=false beside storage.s3 renders (MinIO-off values keep working)"
else echo "  FAIL: minio.enabled=false beside storage.s3 does not render"; fail=1; fi

# Render the Install command's actual --set flags, substituting only its generated secrets and
# bucket placeholder, and answering for the cluster `helm install` would ask. Parse the flags as data: never execute commands copied from the docs.
INSTALL_SECRET=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
INSTALL_ARGS=()
while read -r flag value; do
  INSTALL_ARGS+=("$flag" "$value")
done < <(awk -v secret="$INSTALL_SECRET" '
  /^helm install vexa / { install=1; next }
  install && /^```/ { exit }
  install {
    sub(/[[:space:]]*\\$/, "")
    gsub(/"\$\(openssl rand -hex 32\)"/, secret)
    sub(/<your bucket>/, "b")
    print
  }
' "$HELM_DIR/../../../../shared/docs/docs/deployment-kubernetes.mdx")
if INSTALL="$(helm template vexa "$CHART" -n vexa "${INSTALL_ARGS[@]}" --set agentWorkspaces.claim=none 2>&1)" && [ -n "$INSTALL" ]; then
  echo "  OK: documented Install command flags render successfully"
  exact 0 'CHANGE_ME' "documented Install has no published admin token" "$INSTALL"
  exact 3 "^  (ADMIN_API_TOKEN|INTERNAL_API_SECRET|NEXTAUTH_SECRET): \"$INSTALL_SECRET\"$" \
    "documented Install supplies all three secrets" "$INSTALL"
else
  echo "  FAIL: documented Install command flags did not render: $INSTALL"; fail=1
fi

# Negative controls — each MUST fail to render, with the message that names the fix.
# ── gateway-identity.v1 + the one MCP server (Vexa-ai/vexa#1783) ────────────────────────────────────────
# The gateway signs the identity it resolved with an Ed25519 PRIVATE key that only it mounts;
# meeting-api and the credential broker verify with the PUBLIC key and cannot sign.
# identity verifies delegation tokens (delegation.v1).
need 1 'key: VEXA_MCP_DELEGATION_SECRET'   "delegation key on admin-api"
exact 0 'VEXA_GATEWAY_IDENTITY_SECRET' "no shared identity secret anywhere (the HMAC key is gone)"
exact 1 'name: VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE$' "the signing-key path is set on one workload"
exact 1 'name: VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE$' "the public-key path on meeting-api"
# Each Deployment, one document at a time: which mounts the signing Secret, which the public ConfigMap.
identity_mounts() {  # identity_mounts <render> → "<deployment> <signing|public>" per mount
  awk '/^---/{name=""} /^kind: Deployment/{d=1} /^kind: /&&!/Deployment/{d=0}
       d&&/^  name: /&&name==""{name=$2}
       d&&/secretName: vexa-vexa-identity-signing-key$/{print name" signing"}
       d&&/name: vexa-vexa-identity-public-key$/{print name" public"}' <<< "$1" | sort
}
WANT_MOUNTS="vexa-vexa-gateway signing
vexa-vexa-meeting-api public"
if [ "$(identity_mounts "$RENDER")" = "$WANT_MOUNTS" ]; then
  echo "  OK: the signing key is mounted by the gateway alone; the public key by its one verifier"
else
  echo "  FAIL: identity key mounts — got: $(identity_mounts "$RENDER" | tr '\n' ';')"; fail=1
fi
# The pair: a generated Ed25519 private key, and a public key that IS its public half (openssl
# derives it independently of the chart's certificate trick). No key material is printed.
identity_pair_ok() {  # identity_pair_ok <render>
  local priv pub derived tmp
  tmp="$(mktemp -d)"
  priv="$(awk '/^  signing-key.pem: /{print $2}' <<< "$1")"
  pub="$(awk '/^  public-key.pem: \|/{f=1;next} f&&/^    /{sub(/^    /,"");print;next} f{exit}' <<< "$1")"
  [ -n "$priv" ] && [ -n "$pub" ] || { rm -rf "$tmp"; return 1; }
  printf '%s' "$priv" | base64 -d > "$tmp/k" 2>/dev/null || printf '%s' "$priv" | base64 -D > "$tmp/k"
  openssl pkey -in "$tmp/k" -noout -text 2>/dev/null | has 'ED25519 Private-Key' || { rm -rf "$tmp"; return 1; }
  derived="$(openssl pkey -in "$tmp/k" -pubout 2>/dev/null)"
  rm -rf "$tmp"
  [ "$derived" = "$pub" ]
}
if command -v openssl >/dev/null 2>&1; then
  if identity_pair_ok "$RENDER"; then
    echo "  OK: a generated Ed25519 signing key, and the ConfigMap's public key is its public half"
  else
    echo "  FAIL: the identity Secret/ConfigMap are not a matching Ed25519 pair"; fail=1
  fi
  OWN_KEY="$(openssl genpkey -algorithm ed25519 2>/dev/null)"
  OWN="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set-string identity.signingKey="$OWN_KEY")"
  if identity_pair_ok "$OWN" \
     && [ "$(awk '/^  signing-key.pem: /{print $2}' <<< "$OWN")" = "$(printf '%s' "$OWN_KEY" | base64 | tr -d '\n')" ]; then
    echo "  OK: identity.signingKey is used as given and its public half derived"
  else
    echo "  FAIL: identity.signingKey wiring"; fail=1
  fi
  unset OWN_KEY OWN
  NOT_ED="$(openssl genpkey -algorithm ec -pkeyopt ec_paramgen_curve:P-256 2>/dev/null)"
  if ! helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set-string identity.signingKey="$NOT_ED" >/dev/null 2>&1; then
    echo "  OK: a signing key that is not Ed25519 refuses the render"
  else
    echo "  FAIL: a P-256 identity.signingKey rendered"; fail=1
  fi
  unset NOT_ED
else
  echo "  SKIP: openssl not installed — identity key pair not cross-checked"
fi
# ADR-0037: the chart deploys the assembled MCP server and the gateway relays /mcp to it.
need 1 'name: vexa-vexa-mcp$' "mcp Service/Deployment rendered"
if grep -A1 'name: MCP_URL$' <<< "$RENDER" | has 'value: "http://vexa-vexa-mcp:8010"'; then
  echo "  OK: the gateway relays /mcp to the chart's MCP service"
else
  echo "  FAIL: gateway MCP_URL does not name vexa-vexa-mcp:8010"; fail=1
fi
# The second wall: only legitimate callers reach meeting-api, and bots keep their callbacks into it.
need 1 'name: vexa-vexa-meeting-api-ingress$' "meeting-api ingress NetworkPolicy"
np_meeting="$(awk '/name: vexa-vexa-meeting-api-ingress/{p=1} p{print} p&&/^---/{exit}' <<< "$RENDER")"
if grep -q 'runtime.managed: "true"' <<< "$np_meeting"; then
  echo "  OK: meeting-api admits bots (runtime-managed) for their callbacks"
else
  echo "  FAIL: meeting-api NetworkPolicy does not admit bot callbacks"; fail=1
fi
# The runtime admits its one caller only; spawned workloads take no inbound connection and reach
# only what a bot needs, never a private address outside those rules.
np_rt="$(awk '/name: vexa-vexa-runtime-ingress/{p=1} p{print} p&&/^---/{exit}' <<< "$RENDER")"
np_bot="$(awk '/name: vexa-vexa-bot-egress/{p=1} p{print} p&&/^---/{exit}' <<< "$RENDER")"
np_wl_in="$(awk '/name: vexa-vexa-workloads-ingress/{p=1} p{print} p&&/^---/{exit}' <<< "$RENDER")"
if [ "$(grep -c 'app.kubernetes.io/component:' <<< "$np_rt")" = 2 ] \
    && grep -q 'component: meeting-api$' <<< "$np_rt" \
    && ! grep -q 'runtime.managed' <<< "$np_rt"; then
  echo "  OK: the runtime admits meeting-api only"
else echo "  FAIL: runtime ingress NetworkPolicy is not meeting-api only"; fail=1; fi
if grep -q 'runtime.managed: "true"' <<< "$np_wl_in" && ! grep -q '^  ingress:' <<< "$np_wl_in"; then
  echo "  OK: spawned workloads take no inbound connection"
else echo "  FAIL: spawned workloads accept inbound connections"; fail=1; fi
for c in meeting-api redis; do
  if grep -q "component: $c\$" <<< "$np_bot"; then echo "  OK: bots reach $c"
  else echo "  FAIL: bot egress does not allow $c"; fail=1; fi
done
for c in gateway runtime admin-api postgres; do
  if grep -q "component: $c\$" <<< "$np_bot"; then echo "  FAIL: bot egress allows $c"; fail=1
  else echo "  OK: bots cannot reach $c"; fi
done
if grep -q -- '- 10.0.0.0/8' <<< "$np_bot" && grep -q -- '- 169.254.0.0/16' <<< "$np_bot"; then :
else echo "  FAIL: workload egress does not exclude the private and metadata ranges"; fail=1; fi
echo "  OK: workload internet egress excludes the private and metadata ranges"
np_off="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set networkPolicy.enabled=false)"
if grep -qE 'name: vexa-vexa-(meeting-api|runtime|workloads)-ingress|name: vexa-vexa-bot-egress' <<< "$np_off"; then
  echo "  FAIL: networkPolicy.enabled=false still renders a policy"; fail=1
else echo "  OK: networkPolicy.enabled=false renders none of the policies"; fi
# The runtime caller credential reaches the runtime and its caller, nothing else.
holders="$(awk '/^# Source: /{src=$3} /key: RUNTIME_API_TOKEN$/{print src}' <<< "$RENDER" | sort -u | tr '\n' ' ')"
if [ "$holders" = "vexa/templates/meeting-api/deployment.yaml vexa/templates/runtime/deployment.yaml " ]; then
  echo "  OK: RUNTIME_API_TOKEN reaches the runtime and meeting-api only"
else echo "  FAIL: RUNTIME_API_TOKEN holders are: $holders"; fail=1; fi
rt_secret="$(awk '/^  RUNTIME_API_TOKEN: /{print $2}' <<< "$RENDER" | tr -d '"')"
if [ "${#rt_secret}" -ge 32 ]; then echo "  OK: an empty secrets.runtimeApiToken renders a generated token"
else echo "  FAIL: no generated RUNTIME_API_TOKEN in the chart Secret"; fail=1; fi
refuse_rt="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set secrets.runtimeApiToken=short 2>&1 || true)"
if grep -q 'secrets.runtimeApiToken must be 32+ bytes' <<< "$refuse_rt"; then echo "  OK: a short secrets.runtimeApiToken is refused"
else echo "  FAIL: a short secrets.runtimeApiToken rendered"; fail=1; fi
# The chart's redis requires a password; each of its four clients expands it into its URL.
redis_dep="$(awk '/stores\/redis-deployment.yaml/{f=1} f{print} f&&/^---/{exit}' <<< "$RENDER")"
if grep -q -- '- "--requirepass"' <<< "$redis_dep" && grep -A1 -- '- "--requirepass"' <<< "$redis_dep" | has '\$(REDIS_PASSWORD)'; then
  echo "  OK: redis requires a password"
else echo "  FAIL: redis does not require a password"; fail=1; fi
n_urls="$(grep -cE 'value: "redis://:\$\(REDIS_PASSWORD\)@vexa-vexa-redis' <<< "$RENDER" || true)"
if [ "$n_urls" = 4 ]; then echo "  OK: the four redis clients carry the password in their URL"
else echo "  FAIL: $n_urls redis URL(s) carry the password, want 4"; fail=1; fi
if grep -qE 'value: "redis://vexa-vexa-redis' <<< "$RENDER"; then
  echo "  FAIL: a redis URL without the password is rendered"; fail=1
else echo "  OK: no password-less redis URL"; fi
for f in identity/deployment gateway/deployment meeting-api/deployment runtime/deployment; do
  block="$(awk "/${f/\//\\/}.yaml/{f=1} f{print} f&&/^---/{exit}" <<< "$RENDER")"
  pw_line="$(grep -n 'name: REDIS_PASSWORD$' <<< "$block" | sed -n 1p | cut -d: -f1)"
  url_line="$(grep -nE 'name: (VEXA_)?REDIS_URL$' <<< "$block" | sed -n 1p | cut -d: -f1)"
  if [ -n "$pw_line" ] && [ -n "$url_line" ] && [ "$pw_line" -lt "$url_line" ]; then :
  else echo "  FAIL: $f does not define REDIS_PASSWORD before its redis URL"; fail=1; fi
done
echo "  OK: every redis client defines REDIS_PASSWORD before the URL that expands it"
refuse_redis="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set secrets.redisPassword=short 2>&1 || true)"
if grep -q 'secrets.redisPassword must be 32+' <<< "$refuse_redis"; then echo "  OK: a short secrets.redisPassword is refused"
else echo "  FAIL: a short secrets.redisPassword rendered"; fail=1; fi
if grep -A1 'name: INTERNAL_API_SECRET$' <<< "$(awk '/runtime\/deployment.yaml/{f=1} f{print} f&&/^---/{exit}' <<< "$RENDER")" | has secretKeyRef; then
  echo "  FAIL: the runtime still carries INTERNAL_API_SECRET"; fail=1
else echo "  OK: the runtime carries no internal-tier secret"; fi

refuse() {  # refuse <label> <expected-message-regex> <helm args...>
  local label="$1" want="$2" out; shift 2
  if out="$(helm template vexa "$CHART" -n vexa "$@" 2>&1)"; then
    echo "  FAIL: $label — rendered, must refuse"; fail=1
  elif grep -qE "$want" <<< "$out"; then echo "  OK: $label → refused with the actionable message"
  else echo "  FAIL: $label — refused without the expected message: $(grep -m1 Error <<< "$out")"; fail=1; fi
}
# ── calendar.internalFeedAllow / calendar.autoJoinBlock — operator calendar settings ────────────
# Empty by default (no internal feed, no deployment block); a set value reaches exactly the services
# that read it: the feed allowance admin-api (save) and meeting-api (fetch), the block list meeting-api.
cal_env() {  # cal_env <template> <key> [helm args…] → the value line under that env name
  local t="$1" k="$2"; shift 2
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s "templates/$t" "$@" \
    | grep -A1 "name: $k\$" | grep 'value:' | sed -n 1p
}
for t in identity/deployment.yaml meeting-api/deployment.yaml; do
  if [ "$(cal_env $t VEXA_CALENDAR_FEED_ALLOW)" = '              value: ""' ]; then
    echo "  OK: $t VEXA_CALENDAR_FEED_ALLOW empty by default"
  else echo "  FAIL: $t VEXA_CALENDAR_FEED_ALLOW not empty by default"; fail=1; fi
  if cal_env $t VEXA_CALENDAR_FEED_ALLOW --set 'calendar.internalFeedAllow=cal.corp.example\,10.20.0.0/16' \
       | has 'value: "cal.corp.example,10.20.0.0/16"'; then
    echo "  OK: $t carries calendar.internalFeedAllow"
  else echo "  FAIL: $t ignores calendar.internalFeedAllow"; fail=1; fi
done
if cal_env meeting-api/deployment.yaml VEXA_AUTO_JOIN_BLOCK --set calendar.autoJoinBlock=gated.example \
     | has 'value: "gated.example"' \
   && [ "$(cal_env meeting-api/deployment.yaml VEXA_AUTO_JOIN_BLOCK)" = '              value: ""' ]; then
  echo "  OK: meeting-api VEXA_AUTO_JOIN_BLOCK empty by default, carries calendar.autoJoinBlock"
else echo "  FAIL: meeting-api VEXA_AUTO_JOIN_BLOCK plumbing"; fail=1; fi
if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" | has 'VEXA_CALENDAR_FEED_ALLOW' \
   && ! helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s templates/gateway/deployment.yaml \
        | has 'VEXA_CALENDAR_FEED_ALLOW'; then
  echo "  OK: the feed allowance reaches no other service (gateway checked)"
else echo "  FAIL: feed allowance placement"; fail=1; fi

refuse "no storage.s3 (chart defaults)" 'storage\.s3 is incomplete, missing: storage\.s3\.endpoint, storage\.s3\.bucket, storage\.s3\.existingSecret' \
  --set secrets.internalApiSecret=x
refuse "own LiveKit servers without the broker's bot accounts" 'meetingApi\.calls\.ownServers needs the credential broker' \
  -f "$CHART/values-test.yaml" --set meetingApi.calls.ownServers=true --set credentialBroker.enabled=false
refuse "own LiveKit servers with the broker but no bot accounts" 'meetingApi\.calls\.ownServers needs the credential broker' \
  -f "$CHART/values-test.yaml" --set meetingApi.calls.ownServers=true --set credentialBroker.enabled=true --set credentialBroker.botAccounts=false
refuse "stale minio.enabled=true" 'minio\.enabled=true is no longer supported.*data-vexa-vexa-minio-0' \
  -f "$CHART/values-test.yaml" --set minio.enabled=true
refuse "endpoint without a scheme" 'storage\.s3\.endpoint must be a full URL' \
  -f "$CHART/values-test.yaml" --set storage.s3.endpoint=minio:9000
refuse "region with whitespace" 'storage\.s3\.region must be a region name such as us-east-1' \
  -f "$CHART/values-test.yaml" --set 'storage.s3.region=us east'
refuse "region with an INI injection" 'storage\.s3\.region must be a region name such as us-east-1' \
  -f "$CHART/values-test.yaml" --set $'storage.s3.region=us-east-1\nca_bundle=/tmp/other-ca'
refuse "no existingSecret" 'missing: storage\.s3\.existingSecret' \
  -f "$CHART/values-test.yaml" --set storage.s3.existingSecret=
refuse "CA bundle named twice" 'set configMapName or secretName, not both' \
  -f "$CHART/values-test.yaml" --set storage.s3.caBundle.configMapName=a --set storage.s3.caBundle.secretName=b
refuse "extraEnv still setting S3_ENDPOINT" 'meetingApi\.extraEnv sets S3_ENDPOINT' \
  -f "$CHART/values-test.yaml" --set-json 'meetingApi.extraEnv=[{"name":"S3_ENDPOINT","value":"http://old"}]'
for k in AWS_DEFAULT_REGION AWS_CA_BUNDLE AWS_PROFILE AWS_SHARED_CREDENTIALS_FILE; do
  refuse "extraEnv setting $k" \
    "meetingApi\\.extraEnv sets $k, which the chart now sets from storage\\.s3\\. Put the value in storage\\.s3 and remove it from meetingApi\\.extraEnv\\." \
    -f "$CHART/values-test.yaml" --set "meetingApi.extraEnv[0].name=$k" --set 'meetingApi.extraEnv[0].value=override'
done

# NEXTAUTH_SECRET has no published default: empty generates one, a published or short value refuses.
nextauth() {  # nextauth <helm args...> → the NEXTAUTH_SECRET the chart's Secret renders
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" --show-only templates/secret.yaml \
    | sed -nE 's/^  NEXTAUTH_SECRET: "(.*)"$/\1/p' | sed -n 1p
}
GEN="$(nextauth)"
if [ "${#GEN}" -ge 32 ] && [ "$GEN" != "dev-nextauth-secret" ]; then
  echo "  OK: an empty secrets.nextauthSecret renders a generated ${#GEN}-character secret"
else echo "  FAIL: empty secrets.nextauthSecret rendered '$GEN'"; fail=1; fi
[ "$(nextauth)" != "$GEN" ] && echo "  OK: each render without a release Secret mints its own value" \
  || { echo "  FAIL: two renders minted the same NEXTAUTH_SECRET"; fail=1; }
GIVEN=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
[ "$(nextauth --set secrets.nextauthSecret=$GIVEN)" = "$GIVEN" ] && echo "  OK: a given secrets.nextauthSecret is used as is" \
  || { echo "  FAIL: a given secrets.nextauthSecret did not render"; fail=1; }
for weak in dev-nextauth-secret DEV-NEXTAUTH-SECRET vexa-lite-nextauth-secret short-secret; do
  refuse "secrets.nextauthSecret=$weak" 'secrets\.nextauthSecret must be 32\+ bytes and not a value published' \
    -f "$CHART/values-test.yaml" --set "secrets.nextauthSecret=$weak"
done
exact 0 'dev-nextauth-secret' "no published NEXTAUTH_SECRET in the default render"

# ADMIN_API_TOKEN has no published default either: it was `CHANGE_ME`, and admin-api, meeting-api and
# flows now refuse that and every other value this repository published for the admin key. Empty
# generates one (and an upgrade keeps the release Secret's, by lookup), a published value refuses.
admin_token() {  # admin_token <helm args...> → the ADMIN_API_TOKEN the chart's Secret renders
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" --show-only templates/secret.yaml \
    | sed -nE 's/^  ADMIN_API_TOKEN: "(.*)"$/\1/p' | sed -n 1p
}
AGEN="$(admin_token)"
if [ "${#AGEN}" -ge 32 ] && [ "$AGEN" != "CHANGE_ME" ]; then
  echo "  OK: an empty secrets.adminApiToken renders a generated ${#AGEN}-character token"
else echo "  FAIL: empty secrets.adminApiToken rendered '${AGEN:0:8}…'"; fail=1; fi
[ "$(admin_token)" != "$AGEN" ] && echo "  OK: each render without a release Secret mints its own admin token" \
  || { echo "  FAIL: two renders minted the same ADMIN_API_TOKEN"; fail=1; }
[ "$(admin_token --set secrets.adminApiToken=$GIVEN)" = "$GIVEN" ] && echo "  OK: a given secrets.adminApiToken is used as is" \
  || { echo "  FAIL: a given secrets.adminApiToken did not render"; fail=1; }
for weak in CHANGE_ME changeme dev-admin-token test-admin-token ci-admin-token your-secret token; do
  refuse "secrets.adminApiToken=$weak" 'secrets\.adminApiToken is a value published in the Vexa repository' \
    -f "$CHART/values-test.yaml" --set "secrets.adminApiToken=$weak"
done
grep -q 'adminApiToken: ""' "$CHART/values.yaml" && echo "  OK: values.yaml ships no admin token" \
  || { echo "  FAIL: values.yaml ships a default secrets.adminApiToken"; fail=1; }
exact 0 '^  ADMIN_API_TOKEN: "(CHANGE_ME|test-admin-token)"$' "no published ADMIN_API_TOKEN in the default render"

# The three keys running bots depend on. An upgrade must keep the values the earlier release used, or
# the bots that are in a meeting are refused; a new install gets a value of its own for each.
bot_keys() {  # bot_keys <helm args...> → what the chart's Secret renders for the three, in order
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" --show-only templates/secret.yaml \
    | sed -nE 's/^  (MEETING_TOKEN_SECRET|BOT_REDIS_PASSWORD_SECRET|RUNTIME_CALLBACK_SECRET): "(.*)"$/\2/p'
}
BK="$(bot_keys --set secrets.adminApiToken= --set secrets.runtimeApiToken=)"
[ "$(sort -u <<< "$BK" | awk 'length($0)==64' | wc -l | tr -d ' ')" = 3 ] \
  && echo "  OK: a new install generates a value of its own for each of the three bot keys" \
  || { echo "  FAIL: the three bot keys of a new install are not three generated values"; fail=1; }
BT=short-but-in-use
[ "$(bot_keys --set secrets.adminApiToken=$GIVEN --set secrets.runtimeApiToken=${GIVEN}r)" = "$GIVEN
$GIVEN
${GIVEN}r" ] && echo "  OK: a render without a cluster takes the given admin and runtime tokens, the same each time" \
  || { echo "  FAIL: the bot keys do not follow the given admin and runtime tokens"; fail=1; }
[ "$(bot_keys --set secrets.adminApiToken=$GIVEN --set secrets.meetingTokenSecret=$BT --set secrets.botRedisPasswordSecret=$BT \
     --set secrets.runtimeCallbackSecret=$BT)" = "$BT
$BT
$BT" ] && echo "  OK: given bot keys are used as they are, equal and short ones too" \
  || { echo "  FAIL: given bot keys did not render as given"; fail=1; }
# The live Secret is only seen in a cluster, so the rule itself is rendered with a stand-in for it.
BKC="$(mktemp -d)"; cp -R "$CHART" "$BKC/vexa"
cat > "$BKC/vexa/templates/zz-bot-keys.yaml" <<'TPL'
upgrade: {{ include "vexa.botKey" (dict "given" "" "live" "" "liveEarlier" "in-use" "givenEarlier" "new-admin") }}
kept: {{ include "vexa.botKey" (dict "given" "" "live" "own" "liveEarlier" "in-use" "givenEarlier" "new-admin") }}
changed: {{ include "vexa.botKey" (dict "given" "mine" "live" "own" "liveEarlier" "in-use" "givenEarlier" "new-admin") }}
TPL
[ "$(helm template vexa "$BKC/vexa" -n vexa -f "$CHART/values-test.yaml" --show-only templates/zz-bot-keys.yaml | grep -E '^[a-z]+: ')" = "upgrade: in-use
kept: own
changed: mine" ] && echo "  OK: an upgrade keeps the token the live Secret holds, then the key's own value, unless one is given" \
  || { echo "  FAIL: an upgrade does not keep the values running bots use"; fail=1; }
rm -rf "${BKC:?}"
bot_key_refs() {  # bot_key_refs <helm args...> → "<Deployment> <variable> <Secret>/<key>", sorted
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" | python3 -c '
import sys, yaml
for d in yaml.safe_load_all(sys.stdin):
    pod = ((d or {}).get("spec") or {}).get("template") if isinstance(d, dict) else None
    if not isinstance(pod, dict): continue
    for c in pod["spec"].get("containers", []) + pod["spec"].get("initContainers", []):
        for e in c.get("env") or []:
            if e["name"] in ("MEETING_TOKEN_SECRET", "BOT_REDIS_PASSWORD_SECRET", "RUNTIME_CALLBACK_SECRET"):
                r = e["valueFrom"]["secretKeyRef"]
                print(d["metadata"]["name"], e["name"], r["name"] + "/" + r["key"])' | sort
}
check_refs() {  # check_refs <label> <want> <helm args...>
  local label="$1" want="$2" got; shift 2
  got="$(bot_key_refs "$@")"
  if [ "$got" = "$want" ]; then echo "  OK: $label"; else echo "  FAIL: $label — got: $got"; fail=1; fi
}
check_refs "the bot keys reach meeting-api, and the callback key the runtime too; nobody else" \
"vexa-vexa-meeting-api BOT_REDIS_PASSWORD_SECRET vexa-vexa-secrets/BOT_REDIS_PASSWORD_SECRET
vexa-vexa-meeting-api MEETING_TOKEN_SECRET vexa-vexa-secrets/MEETING_TOKEN_SECRET
vexa-vexa-meeting-api RUNTIME_CALLBACK_SECRET vexa-vexa-secrets/RUNTIME_CALLBACK_SECRET
vexa-vexa-runtime RUNTIME_CALLBACK_SECRET vexa-vexa-secrets/RUNTIME_CALLBACK_SECRET"
check_refs "an operator's own Secret is read at the keys it already holds, so an upgrade needs nothing" \
"vexa-vexa-meeting-api BOT_REDIS_PASSWORD_SECRET mine/ADMIN_API_TOKEN
vexa-vexa-meeting-api MEETING_TOKEN_SECRET mine/ADMIN_API_TOKEN
vexa-vexa-meeting-api RUNTIME_CALLBACK_SECRET mine/RUNTIME_API_TOKEN
vexa-vexa-runtime RUNTIME_CALLBACK_SECRET mine/RUNTIME_API_TOKEN" \
  --set secrets.existingSecretName=mine --set secrets.existingSecretKeys=null
check_refs "secrets.existingSecretKeys names the keys of an operator's own Secret" \
"vexa-vexa-meeting-api BOT_REDIS_PASSWORD_SECRET mine/B
vexa-vexa-meeting-api MEETING_TOKEN_SECRET mine/A
vexa-vexa-meeting-api RUNTIME_CALLBACK_SECRET mine/C
vexa-vexa-runtime RUNTIME_CALLBACK_SECRET mine/C" --set secrets.existingSecretName=mine \
  --set secrets.existingSecretKeys.meetingToken=A --set secrets.existingSecretKeys.botRedisPassword=B \
  --set secrets.existingSecretKeys.runtimeCallback=C

# The admin list is admin-api's (VEXA_ADMIN_EMAILS).
admin_emails() {  # admin_emails <helm args...> → the value admin-api's VEXA_ADMIN_EMAILS renders to
  # awk reads the whole render: a reader that stops early SIGPIPEs helm, and under pipefail that
  # failed this script (exit 141) whenever the render outran the pipe buffer.
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@" \
    | awk '/name: vexa-vexa-admin-api$/{d=1} d && !done && /name: VEXA_ADMIN_EMAILS/{getline; print; done=1}' \
    | sed -E 's/.*value: "?([^"]*)"?/\1/'
}
check_admins() {  # check_admins <label> <want> <helm args...>
  local label="$1" want="$2" got; shift 2
  got="$(admin_emails "$@")"
  if [ "$got" = "$want" ]; then echo "  OK: $label"; else echo "  FAIL: $label — want '$want' got '$got'"; fail=1; fi
}
check_admins "adminApi.adminEmails reaches admin-api" "a@example.com" --set adminApi.adminEmails=a@example.com
check_admins "unset is empty" ""

# ── Connections: the credential broker (credential-broker.v1, ADR-0040) ──────────────────────────
# The broker serves bot accounts alone: it admits meeting-api, which mounts the bots key and not the store's.
echo "=== credential broker ==="
need 1 'name: vexa-vexa-credential-broker$'        "broker Deployment/Service name"
need 1 '^kind: NetworkPolicy'                      "broker NetworkPolicy"
need 1 'name: vexa-vexa-credential-broker-state'   "broker state PVC"
need 1 'helm.sh/resource-policy: keep'             "broker keys Secret kept across uninstall"
need 1 'value: bots$'                              "the broker serves the bot-account routes"
exact 0 'VEXA_CONNECTIONS_(AGENT|HUMAN|GIT|SENSORS|SIGNALS)_KEY_FILE' "no other role's key"
# 3 component labels: the policy's own two (metadata + podSelector) and the one admitted source.
NP="$(awk '/Source: vexa\/templates\/networkpolicy-credential-broker.yaml/,/^---/' <<< "$RENDER")"
if grep -q 'component: meeting-api' <<< "$NP" \
   && [ "$(grep -c 'component: ' <<< "$NP")" -eq 3 ]; then echo "  OK: NetworkPolicy admits exactly meeting-api"
else echo "  FAIL: NetworkPolicy ingress is not exactly meeting-api"; fail=1; fi
MAPI="$(awk '/Source: vexa\/templates\/meeting-api\/deployment.yaml/,/^---/' <<< "$RENDER")"
if grep -q 'key: bots.key, path: bots/key' <<< "$MAPI" && ! grep -qE 'key: (agent|human|git|store).key' <<< "$MAPI" \
   && grep -q 'name: VEXA_BOT_ACCOUNTS_BROKER_URL' <<< "$MAPI" && grep -q 'name: VEXA_BOT_ACCOUNTS_KEY_FILE' <<< "$MAPI" \
   && grep -q 'name: VEXA_CONNECTIONS_BOTS_KEY_FILE' <<< "$RENDER"; then
  echo "  OK: meeting-api mounts the bots key only, and the broker reads it"
else echo "  FAIL: bot-account key wiring"; fail=1; fi
NOBOTS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set credentialBroker.botAccounts=false)"
if ! grep -qE 'VEXA_BOT_ACCOUNTS_|VEXA_CONNECTIONS_BOTS_KEY_FILE|bots.key, path|name: vexa-vexa-credential-broker$' <<< "$NOBOTS" \
   && [ "$(grep -cE 'name: vexa-vexa-credential-broker-(state|keys)$' <<< "$NOBOTS")" -eq 2 ]; then
  echo "  OK: botAccounts=false runs no broker and keeps its volume and keys"
else echo "  FAIL: botAccounts=false still runs the broker, or drops its volume or keys"; fail=1; fi
# routes=own: a service of the operator's own signs the calls. Each role has its key, a role left out has none, and the one more
# source the broker admits is the one named.
OWN="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set credentialBroker.routes=own --set 'credentialBroker.own.handOuts={git}' \
  --set 'credentialBroker.own.callers[0].podSelector.matchLabels.app=my-service')"
if grep -q 'value: own$' <<< "$OWN" && [ "$(grep -cE 'name: VEXA_CONNECTIONS_(AGENT|HUMAN|GIT)_KEY_FILE' <<< "$OWN")" -eq 3 ] \
   && [ "$(grep -cE 'key: (agent|human|git)\.key, path' <<< "$OWN")" -eq 3 ] && [ "$(grep -cE '^  (agent|human|git)\.key: ' <<< "$OWN")" -eq 3 ] \
   && ! grep -qE 'VEXA_CONNECTIONS_SENSORS_KEY_FILE|sensors\.key' <<< "$OWN" \
   && grep -q 'app: my-service' <<< "$(awk '/Source: vexa\/templates\/networkpolicy-credential-broker.yaml/,/^---/' <<< "$OWN")"; then
  echo "  OK: routes=own gives each named role its key and admits the named caller"
else echo "  FAIL: credentialBroker.routes=own wiring"; fail=1; fi
refuse "a broker of unknown routes" 'credentialBroker\.routes: bots or own' -f "$CHART/values-test.yaml" --set credentialBroker.routes=brain
refuse "routes=own where the chart runs no broker" 'credentialBroker\.routes: own needs this chart' \
  -f "$CHART/values-test.yaml" --set credentialBroker.routes=own --set credentialBroker.botAccounts=false
refuse "a hand-out of an unknown role" 'credentialBroker\.own\.handOuts: git and sensors only' \
  -f "$CHART/values-test.yaml" --set credentialBroker.routes=own --set 'credentialBroker.own.handOuts={bots}'
# A NetworkPolicy rule whose `from` or `to` is empty or absent admits every address. Every rule the
# chart renders names its peers, but the front doors' own ports, for each way a peer list can end up
# empty: bot accounts off, no external flows engine, an engine with no peers named.
peers_check() { python3 -c '
import sys, yaml
want = sys.argv[1]
open_doors = {("vexa-vexa-gateway-ingress", 8000), ("vexa-vexa-dashboard-ingress", 3000)}
bad, seen, broker = [], 0, None
for d in yaml.safe_load_all(sys.stdin):
    if not d or d.get("kind") != "NetworkPolicy": continue
    name, spec = d["metadata"]["name"], d["spec"]; seen += 1
    if name == "vexa-vexa-credential-broker": broker = spec
    for rule in spec.get("ingress") or []:
        ports = [p.get("port") for p in rule.get("ports") or []]
        if not rule.get("from") and not ("from" not in rule and len(ports) == 1 and (name, ports[0]) in open_doors):
            bad.append((name, "ingress", ports))
    for rule in spec.get("egress") or []:
        if not rule.get("to"): bad.append((name, "egress", rule.get("ports")))
who = sorted({(p["podSelector"]["matchLabels"].get("app.kubernetes.io/component") or p["podSelector"]["matchLabels"].get("app"))
              for r in (broker or {}).get("ingress") or [] for p in r.get("from") or []})
ok = not bad and seen and (broker is not None) == bool(want) and (broker or {}).get("policyTypes", ["Ingress"]) == ["Ingress"] and ",".join(who) == want
if not ok: print(seen, bad, who)
sys.exit(0 if ok else 1)
' "$1"; }
np_case() {  # np_case <label> <the broker's admitted components, sorted> <helm args...>
  local label="$1" want="$2"; shift 2
  if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set dashboard.enabled=true --set pgbouncer.enabled=true "$@" | peers_check "$want"; then
    echo "  OK: every NetworkPolicy rule names its peers — $label"
  else echo "  FAIL: a NetworkPolicy rule is open or the broker admits the wrong Pods — $label"; fail=1; fi
}
NP_URL=(--set flows.apiUrl="$FLOWS_URL" --set flows.existingSecret=flows-key)
NP_PEERS=(--set "networkPolicy.flows.peers[0].podSelector.matchLabels.app=flows")
for bots in true false; do
  B=(--set credentialBroker.botAccounts=$bots); M=""; [ "$bots" = true ] && M="meeting-api"
  np_case "botAccounts=$bots, no flows engine" "$M" "${B[@]}"
  np_case "botAccounts=$bots, peers named without flows.apiUrl" "$M" "${B[@]}" "${NP_PEERS[@]}"
  np_case "botAccounts=$bots, flows.apiUrl without peers" "$M" "${B[@]}" "${NP_URL[@]}"
  np_case "botAccounts=$bots, flows.apiUrl and its peers" "$M" "${B[@]}" "${NP_URL[@]}" "${NP_PEERS[@]}"
done
if printf 'kind: NetworkPolicy\nmetadata: {name: vexa-vexa-credential-broker}\nspec: {policyTypes: [Ingress], ingress: [{from: null, ports: [{port: http}]}]}\n' | peers_check "" >/dev/null; then
  echo "  FAIL: (control) an empty from must be caught"; fail=1
else echo "  OK: (control) an empty from is caught"; fi
refuse "a mail relay without the dashboard's address" 'dashboard.mail.smtpHost needs dashboard.publicUrl' \
  -f "$CHART/values-test.yaml" --set dashboard.mail.smtpHost=relay.corp.example
refuse "a mail relay behind an ingress without TLS" 'dashboard.mail.smtpHost needs dashboard.publicUrl' \
  -f "$CHART/values-test.yaml" --set dashboard.mail.smtpHost=relay.corp.example --set ingress.enabled=true --set ingress.host=app.example.test
DASH_URL() { helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set dashboard.mail.smtpHost=relay.corp.example "$@" \
  --show-only templates/dashboard/deployment.yaml | grep -A1 'name: NEXTAUTH_URL$' | grep 'value:' || true; }
TLS_INGRESS=(--set ingress.enabled=true --set ingress.host=app.example.test --set 'ingress.tls[0].hosts[0]=app.example.test')
from_ingress="$(DASH_URL "${TLS_INGRESS[@]}")"
named="$(DASH_URL "${TLS_INGRESS[@]}" --set dashboard.publicUrl=https://vexa.example.test)"
by_hand="$(DASH_URL "${TLS_INGRESS[@]}" --set 'dashboard.extraEnv[0].name=NEXTAUTH_URL' --set 'dashboard.extraEnv[0].value=https://own.example.test')"
if has '"https://app.example.test"' <<< "$from_ingress" && has '"https://vexa.example.test"' <<< "$named" \
   && has 'https://own.example.test' <<< "$by_hand" && [ "$(wc -l <<< "$by_hand")" -eq 1 ]; then
  echo "  OK: the dashboard's address is publicUrl, else the TLS host of the chart's ingress, and extraEnv is left alone"
else echo "  FAIL: dashboard address: ingress=$from_ingress named=$named by_hand=$by_hand"; fail=1; fi
refuse "values that still configure the terminal" 'the chart has no terminal' \
  -f "$CHART/values-test.yaml" --set terminal.publicUrl=https://app.example.test
refuse "openbao backend without an address" 'credentialBroker\.openbao\.address is required' \
  -f "$CHART/values-test.yaml" --set credentialBroker.store.backend=openbao
EXT="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set credentialBroker.existingSecret=my-keys)"
if ! grep -q 'name: vexa-vexa-credential-broker-keys' <<< "$EXT" && [ "$(grep -c 'secretName: my-keys' <<< "$EXT")" -eq 2 ]; then
  echo "  OK: existingSecret replaces the generated keys on both consumers"
else echo "  FAIL: existingSecret wiring"; fail=1; fi
OUTSIDE="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set credentialBroker.existingSecret=my-keys \
  --set credentialBroker.externalUrl=http://brain-broker.brain.svc.cluster.local:8100)"
if ! grep -qE 'vexaai/vexa-credential-broker|name: vexa-vexa-credential-broker(-ingress)?$' <<< "$OUTSIDE" \
   && grep -q 'value: "http://brain-broker.brain.svc.cluster.local:8100"' <<< "$OUTSIDE" \
   && [ "$(grep -c 'secretName: my-keys' <<< "$OUTSIDE")" -eq 1 ] \
   && grep -q 'name: vexa-vexa-credential-broker-state$' <<< "$OUTSIDE"; then
  echo "  OK: with externalUrl this chart runs no broker, meeting-api calls the named one, and the volume stays"
else echo "  FAIL: credentialBroker.externalUrl wiring"; fail=1; fi
refuse "a broker elsewhere without the bots key it was given" 'credentialBroker\.existingSecret: name the Secret' \
  -f "$CHART/values-test.yaml" --set credentialBroker.externalUrl=http://brain-broker:8100
refuse "a broker elsewhere with a path in its address" 'credentialBroker\.externalUrl: http' \
  -f "$CHART/values-test.yaml" --set credentialBroker.existingSecret=my-keys --set credentialBroker.externalUrl=http://brain-broker:8100/x

# The bundled database's password: no published default; an explicit value must be 32+ bytes and not
# published; empty generates one (an existing Secret's value is kept by lookup, live-tested on a cluster).
pg_pw="$(awk '/^  name: postgres-credentials$/{f=1} f&&/^  POSTGRES_PASSWORD: /{print $2; exit}' <<< "$RENDER" | tr -d '"')"
if [ "${#pg_pw}" -ge 32 ] && [ "$pg_pw" != "postgres" ]; then echo "  OK: the bundled database gets a generated password"
else echo "  FAIL: the bundled database password is '${pg_pw:0:8}…' (${#pg_pw} chars)"; fail=1; fi
for bad in postgres POSTGRES changeme short-but-not-published; do
  out="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set database.password="$bad" 2>&1 || true)"
  if grep -q 'database.password must be 32+ bytes and not a value published' <<< "$out"; then :
  else echo "  FAIL: database.password=$bad rendered"; fail=1; fi
done
echo "  OK: an explicit published or short database.password is refused"
good="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
# Render first, then search: `helm … | grep -q` stops reading at the first match, SIGPIPEs helm, and
# under pipefail reports the match as a failure (and a refusal as a pass).
good_render="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set database.password="$good")"
if grep -q "POSTGRES_PASSWORD: \"$good\"" <<< "$good_render"; then
  echo "  OK: an explicit 32+ byte database.password is used as given"
else echo "  FAIL: an explicit database.password was not rendered"; fail=1; fi
# The rotation hook renders only on an upgrade whose live Secret holds a published value (lookup);
# an offline render never sees one, so it renders none. Its run is proven on a live cluster.
upgrade_render="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --is-upgrade)"
if grep -qE 'name: vexa-vexa-postgres-password$' <<< "$upgrade_render"; then
  echo "  FAIL: the postgres-password hook rendered without a published live Secret"; fail=1
else echo "  OK: no postgres-password hook without a published live Secret"; fi
# Its run is live-only (lookup), so the hook itself is rendered here from a copy of the chart with one
# extra template that includes it (the shipped chart has no switch for this): it runs the runtime
# image's python against the API server (no kubectl, which that image no longer carries), its rights
# go when it fails as well as when it succeeds, and no value it handles is on its command line.
HOOK_CHART="$(mktemp -d)"; cp -R "$CHART" "$HOOK_CHART/vexa"
printf '{{ include "vexa.postgresPasswordHook" . }}\n' > "$HOOK_CHART/vexa/templates/zz-render-postgres-password-hook.yaml"
HOOK="$(helm template vexa "$HOOK_CHART/vexa" -n vexa -f "$CHART/values-test.yaml" --is-upgrade 2>&1)" || { echo "  FAIL: the postgres-password hook does not render: $HOOK"; fail=1; }
rm -rf "$HOOK_CHART"
hook_job="$(awk 'BEGIN{RS="\n---\n"} /kind: Job/ && /name: vexa-vexa-postgres-password\n/' <<< "$HOOK")"
hook_role="$(awk 'BEGIN{RS="\n---\n"} /kind: Role\n/ && /name: vexa-vexa-postgres-password\n/' <<< "$HOOK")"
if grep -q 'command: \["python", "-m", "vexa_runtime.ops.pg_password_rotate"\]' <<< "$hook_job" \
   && grep -q 'image: "vexaai/vexa-runtime:' <<< "$hook_job" && ! grep -q 'kubectl ' <<< "$hook_job" \
   && grep -q 'serviceAccountName: vexa-vexa-postgres-password' <<< "$hook_job" \
   && grep -A1 'name: CONSUMERS' <<< "$hook_job" | grep -q 'vexa-vexa-meeting-api'; then
  echo "  OK: the rotation hook runs the runtime image's python against the API server, under its own ServiceAccount"
else echo "  FAIL: the rotation hook's Job"; fail=1; fi
if grep -q 'resources: \["pods/exec"\]' <<< "$hook_role" && grep -q 'resources: \["secrets"\]' <<< "$hook_role" \
   && grep -q 'resources: \["deployments"\]' <<< "$hook_role" && grep -q 'resourceNames: \["vexa-vexa-postgres-0"\]' <<< "$hook_role"; then
  echo "  OK: the rotation hook may exec into the postgres Pod, patch its one Secret and restart the named Deployments"
else echo "  FAIL: the rotation hook's Role"; fail=1; fi
if [ "$(grep -c 'hook-delete-policy": before-hook-creation,hook-succeeded,hook-failed' <<< "$HOOK")" -eq 3 ] \
   && ! grep -qE 'args:|POSTGRES_PASSWORD' <<< "$hook_job"; then
  echo "  OK: the rotation hook's rights are removed on failure too; no value is on its command line"
else echo "  FAIL: the rotation hook keeps its rights after a failure or puts a value on a command line"; fail=1; fi

# Redis holds the delegation live and revocation records (R6-12): it never evicts. The render passes
# noeviction and a maxmemory below the container's memory limit, and refuses any eviction policy.
redis_doc="$(awk 'BEGIN{RS="\n---\n"} /kind: Deployment/ && /component: redis/' <<< "$RENDER")"
policy="$(grep -A1 -- '"--maxmemory-policy"' <<< "$redis_doc" | tail -1 | tr -d ' "-')"
maxmem="$(grep -A1 -- '"--maxmemory"' <<< "$redis_doc" | tail -1 | tr -d ' "-')"
if [ "$policy" = "noeviction" ] && [ "$maxmem" = "768mb" ] && grep -q 'memory: 1Gi' <<< "$redis_doc"; then
  echo "  OK: Redis runs noeviction with maxmemory (768mb) under its 1Gi limit"
else echo "  FAIL: Redis policy '$policy', maxmemory '$maxmem' — it must never evict security state"; fail=1; fi
for bad in allkeys-lru volatile-lru allkeys-random volatile-ttl; do
  if helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set redis.maxmemoryPolicy="$bad" >/dev/null 2>&1; then
    echo "  FAIL: redis.maxmemoryPolicy=$bad rendered"; fail=1
  fi
done
echo "  OK: an eviction policy for Redis is refused at render"

# The runtime creates each spawned Pod's credential Secret and may do nothing else with Secrets.
role="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/runtime/rbac.yaml \
  | sed -n '/^kind: Role$/,/^---/p' | grep -v '^ *#')"
if grep -A1 'resources: \["secrets"\]' <<< "$role" | has 'verbs: \["create"\]$' \
   && [ "$(grep -ci 'secret' <<< "$role")" -eq 1 ]; then
  echo "  OK: the runtime may create Secrets (a spawned Pod's credential env) and nothing more"
else echo "  FAIL: the runtime's Role over Secrets is not create-only"; fail=1; fi

# N-7: the namespace default-deny, both directions, with explicit allows for the chart's Pods.
np_doc() { awk -v n="name: $1" '$0 ~ "^  "n"$"{f=1} f{print} f&&/^---/{exit}' <<< "$RENDER"; }
dd="$(np_doc vexa-vexa-default-deny)"
if grep -q '^  podSelector: {}$' <<< "$dd" && grep -q 'policyTypes: \[Ingress, Egress\]' <<< "$dd"; then
  echo "  OK: a namespace-wide default-deny, ingress and egress"
else echo "  FAIL: no namespace-wide default-deny"; fail=1; fi
for c in gateway dashboard admin-api mcp postgres redis meeting-api runtime; do
  pol="$(np_doc "vexa-vexa-$c-ingress")"
  if grep -q "app.kubernetes.io/component: $c$" <<< "$pol"; then :
  else echo "  FAIL: no ingress allow for $c under the default-deny"; fail=1; fi
done
echo "  OK: every serving component has an explicit ingress allow"
pg="$(np_doc vexa-vexa-postgres-ingress)"
if grep -q 'values: \[admin-api, meeting-api, pgbouncer, migrations\]' <<< "$pg" \
   && ! grep -qE 'runtime.managed|component: (gateway|runtime|mcp|dashboard)$' <<< "$pg"; then
  echo "  OK: only the database's credential holders reach postgres"
else echo "  FAIL: postgres admits more than its credential holders"; fail=1; fi
cpe="$(np_doc vexa-vexa-control-plane-egress)"
if grep -q 'values:' <<< "$cpe" && grep -A3 'operator: NotIn' <<< "$cpe" | has -- '- redis' \
   && grep -A1 'except:' <<< "$cpe" | has -- '- 169.254.0.0/16'; then
  echo "  OK: control-plane egress leaves out postgres and redis and the metadata range"
else echo "  FAIL: control-plane egress"; fail=1; fi
if grep -q -- '- 10.0.0.0/8' <<< "$cpe"; then echo "  FAIL: control-plane egress refuses private ranges by default"; fail=1; fi
off="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set networkPolicy.defaultDeny.enabled=false)"
if grep -q 'name: vexa-vexa-default-deny' <<< "$off"; then echo "  FAIL: defaultDeny.enabled=false still renders the default-deny"; fail=1
else echo "  OK: networkPolicy.defaultDeny.enabled=false renders no default-deny"; fi
# The broker answers readiness on /ready (503 while its store does not), liveness on /health.
broker="$(awk '/deployment-credential-broker.yaml/{f=1} f{print} f&&/^---/{exit}' <<< "$RENDER")"
if grep -A2 'readinessProbe:' <<< "$broker" | has 'path: /ready'; then echo "  OK: the broker's readiness is /ready"
else echo "  FAIL: the broker's readinessProbe is not /ready"; fail=1; fi
# Every generated secret has a way to stay put under a template-only render (GitOps): an existing
# Secret the chart reads instead of generating.
dbx="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set database.existingSecret=my-db)"
if grep -q '^  name: postgres-credentials$' <<< "$dbx"; then echo "  FAIL: database.existingSecret still renders the credentials Secret"; fail=1
elif [ "$(grep -cE 'name: "?my-db"?$' <<< "$dbx")" -ge 3 ]; then echo "  OK: database.existingSecret is the bundled database's and every consumer's credentials"
else echo "  FAIL: database.existingSecret is not wired to the database and its consumers"; fail=1; fi
idx="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set identity.existingSecret=my-id --set-string identity.publicKey=PUBLIC-KEY-PEM)"
if grep -q '^  name: vexa-vexa-identity-signing-key$' <<< "$idx"; then echo "  FAIL: identity.existingSecret still renders a generated signing key"; fail=1
elif grep -q 'secretName: my-id' <<< "$idx" && grep -q 'PUBLIC-KEY-PEM' <<< "$idx"; then
  echo "  OK: identity.existingSecret is the gateway's signing key, its public key given beside it"
else echo "  FAIL: identity.existingSecret wiring"; fail=1; fi
idmiss="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set identity.existingSecret=my-id 2>&1 || true)"
if grep -q 'identity.publicKey is required with identity.existingSecret' <<< "$idmiss"; then echo "  OK: identity.existingSecret without its public key is refused"
else echo "  FAIL: identity.existingSecret rendered without a public key"; fail=1; fi

# ── AN EXTERNAL FLOWS ENGINE (flows.apiUrl) ───────────────────────────────────────────────────────
# The chart runs no flows engine; it can name one. The three consumers of its operator key (the MCP
# edge and the publish edges of meeting-api and admin-api) read VEXA_FLOWS_API_KEY from
# flows.existingSecret, else the chart's flows Secret (flows.apiKey), else secrets.existingSecretName.
flows_key_refs() {  # flows_key_refs <render> → "<secret> <count>" lines for VEXA_FLOWS_API_KEY refs
  grep -A4 -E '^[[:space:]]+- name: VEXA_FLOWS_API_KEY$' <<< "$1" | grep 'key: VEXA_FLOWS_API_KEY' -B1 \
    | sed -nE 's/^[[:space:]]+name: "?([^"]*)"?$/\1/p' | sort | uniq -c | awk '{print $2" "$1}'
}
for src in "secrets.existingSecretName=shared-secrets shared-secrets" "flows.existingSecret=flows-key flows-key" "flows.apiKey=inline-test-key vexa-vexa-flows"; do
  set -- $src
  fk="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set flows.apiUrl="$FLOWS_URL" --set "$1")"
  n_key="$(grep -cE '^  VEXA_FLOWS_API_KEY: "inline-test-key"$' <<< "$fk" || true)"
  if [ "$(flows_key_refs "$fk")" = "$2 3" ] && [ "$n_key" -eq "$([ "$2" = vexa-vexa-flows ] && echo 1 || echo 0)" ]; then
    echo "  OK: $1 — the MCP edge, meeting-api and admin-api read VEXA_FLOWS_API_KEY from $2"
  else echo "  FAIL: $1 — VEXA_FLOWS_API_KEY refs: $(flows_key_refs "$fk" | tr '\n' ';') rendered: $n_key"; fail=1; fi
done
fboth="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set flows.apiUrl="$FLOWS_URL" \
  --set flows.existingSecret=flows-key --set flows.apiKey=inline-test-key 2>&1 || true)"
if grep -q 'flows.apiKey and flows.existingSecret are both set' <<< "$fboth"; then echo "  OK: flows.apiKey with flows.existingSecret is refused"
else echo "  FAIL: flows.apiKey with flows.existingSecret rendered"; fail=1; fi
fnone="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set flows.apiUrl="$FLOWS_URL" 2>&1 || true)"
if grep -q "flows.apiUrl needs the engine's operator key" <<< "$fnone"; then echo "  OK: flows.apiUrl with no key is refused"
else echo "  FAIL: flows.apiUrl rendered with no key"; fail=1; fi

# ── diagnostics.captureSignal — no captured-signal tape by default on Kubernetes ─────────────────
# Both services that decide whether a bot tapes (admin-api's last tier, meeting-api's no-answer
# fallback) get VEXA_CAPTURE_SIGNAL_DEFAULT="false" from the chart defaults; "true" turns it on; any
# other value stops the render.
for t in identity/deployment.yaml meeting-api/deployment.yaml; do
  doc="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s "templates/$t")"
  if grep -A1 'name: VEXA_CAPTURE_SIGNAL_DEFAULT$' <<< "$doc" | has 'value: "false"'; then
    echo "  OK: $t sets VEXA_CAPTURE_SIGNAL_DEFAULT=false by default (no tapes)"
  else echo "  FAIL: $t does not default VEXA_CAPTURE_SIGNAL_DEFAULT to false"; fail=1; fi
  doc="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s "templates/$t" --set diagnostics.captureSignal=true)"
  if grep -A1 'name: VEXA_CAPTURE_SIGNAL_DEFAULT$' <<< "$doc" | has 'value: "true"'; then
    echo "  OK: $t carries diagnostics.captureSignal=true when the operator turns tapes on"
  else echo "  FAIL: $t ignores diagnostics.captureSignal=true"; fail=1; fi
done
doc="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s templates/meeting-api/deployment.yaml \
  --set diagnostics.captureSignalMaxAgeDays=30 --set diagnostics.captureSignalPromotedMaxAgeDays=365 \
  --set diagnostics.captureSignalKeepDays=7 --set diagnostics.captureSignalFaultDays=90 \
  --set-string diagnostics.captureSignalNotice='A copy is kept.')"
if grep -A1 'name: SIGNAL_TAPE_MAX_AGE_DAYS$' <<< "$doc" | has 'value: "30"' \
   && grep -A1 'name: SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS$' <<< "$doc" | has 'value: "365"' \
   && grep -A1 'name: SIGNAL_TAPE_KEEP_DAYS$' <<< "$doc" | has 'value: "7"' \
   && grep -A1 'name: SIGNAL_TAPE_FAULT_DAYS$' <<< "$doc" | has 'value: "90"' \
   && grep -A1 'name: VEXA_CAPTURE_SIGNAL_NOTICE$' <<< "$doc" | has 'value: "A copy is kept."'; then
  echo "  OK: meeting-api carries the ages of a tape and the sentence that tells of it"
else echo "  FAIL: an age of a tape or its notice is not rendered"; fail=1; fi
doc="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s templates/meeting-api/deployment.yaml \
  --set diagnostics.captureSignalMaxAgeDays=0)"
if grep -A1 'name: SIGNAL_TAPE_MAX_AGE_DAYS$' <<< "$doc" | has 'value: "0"'; then
  echo "  OK: an age of 0 reaches meeting-api, which refuses it, and is not read as no age"
else echo "  FAIL: an age of 0 is rendered as no age"; fail=1; fi
for t in identity meeting-api; do
  doc="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s "templates/$t/deployment.yaml" \
    --set-string diagnostics.captureSignalTerms=2027-01-15)"
  if grep -A1 'name: VEXA_CAPTURE_SIGNAL_TERMS$' <<< "$doc" | has 'value: "2027-01-15"'; then
    echo "  OK: $t carries the version of the terms a tape needs"
  else echo "  FAIL: $t does not carry diagnostics.captureSignalTerms"; fail=1; fi
done
refuse "diagnostics.captureSignal not a boolean" 'diagnostics\.captureSignal must be "true" or "false" \(got "maybe"\)' \
  -f "$CHART/values-test.yaml" --set diagnostics.captureSignal=maybe

# The deployment's default transcription language reaches meeting-api as the two env vars its boot
# check reads (transcription-language.v1 DeploymentDefault): empty by default, and a value list
# joined with commas and no spaces, which is the only list form the contract accepts.
lang_env() { awk -v n="$2" '$0 ~ "- name: "n"$" { getline; sub(/^ *value: /, ""); print; exit }' <<< "$1"; }
if [ "$(lang_env "$RENDER" DEFAULT_TRANSCRIPTION_LANGUAGE)" = '""' ] \
   && [ "$(lang_env "$RENDER" DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES)" = '""' ]; then
  echo "  OK: no default transcription language unless one is set"
else echo "  FAIL: default transcription language rendered without being set"; fail=1; fi
lang_r="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set meetingApi.transcriptionLanguage=de --set 'meetingApi.transcriptionAllowedLanguages={de,en}')"
if [ "$(lang_env "$lang_r" DEFAULT_TRANSCRIPTION_LANGUAGE)" = '"de"' ] \
   && [ "$(lang_env "$lang_r" DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES)" = '"de,en"' ]; then
  echo "  OK: meetingApi.transcriptionLanguage/AllowedLanguages render as de and de,en"
else echo "  FAIL: transcription language env: $(lang_env "$lang_r" DEFAULT_TRANSCRIPTION_LANGUAGE) $(lang_env "$lang_r" DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES)"; fail=1; fi

# The read log reaches meeting-api off by default, and as it is set.
read_log_r="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set meetingApi.readLog.enabled=true --set meetingApi.readLog.strict=true --set meetingApi.readLog.keepDays=30 --set secrets.readLogDatabaseUrl=postgresql://w@db/vexa)"
if [ "$(lang_env "$RENDER" READ_LOG_ENABLED)$(lang_env "$RENDER" READ_LOG_STRICT)$(lang_env "$RENDER" READ_LOG_KEEP_DAYS)" = '"false""false"""' ] \
   && ! grep -q '^  READ_LOG_DATABASE_URL:' <<< "$RENDER" \
   && [ "$(lang_env "$read_log_r" READ_LOG_ENABLED)$(lang_env "$read_log_r" READ_LOG_STRICT)$(lang_env "$read_log_r" READ_LOG_KEEP_DAYS)" = '"true""true""30"' ] \
   && grep -q '^  READ_LOG_DATABASE_URL: "postgresql://w@db/vexa"' <<< "$read_log_r"; then
  echo "  OK: the read log is off by default and renders as it is set"
else echo "  FAIL: the read log's settings do not reach meeting-api"; fail=1; fi

# ── THE MCP SERVER ON HELM ────────────────────────────────────────────────────────────────────────
# The MCP takes a caller only through the edge: the MCP Deployment + Service, the gateway's /mcp relay to
# it, and identity (admin-api) with the key delegation tokens are verified with.
doc() {  # doc <kind> <name> <render> → that one rendered document
  awk -v k="kind: $1" -v n="  name: $2" '
    /^---/ { if (hit) { printf "%s", buf; out=1; exit } buf=""; kk=0; nn=0; next }
    { buf = buf $0 "\n"; if ($0 == k) kk=1; if ($0 == n) nn=1; if (kk && nn) hit=1 }
    END { if (hit && !out) printf "%s", buf }' <<< "$3"
}
tb_ok=1
tb() { if eval "$2"; then echo "  OK: $1"; else echo "  FAIL: $1"; tb_ok=0; fail=1; fi; }
mcp_dep="$(doc Deployment vexa-vexa-mcp "$RENDER")"
mcp_svc="$(doc Service vexa-vexa-mcp "$RENDER")"
gw_dep="$(doc Deployment vexa-vexa-gateway "$RENDER")"
ad_dep="$(doc Deployment vexa-vexa-admin-api "$RENDER")"
rt_dep="$(doc Deployment vexa-vexa-runtime "$RENDER")"
m_np="$(doc NetworkPolicy vexa-vexa-mcp-ingress "$RENDER")"
sec="$(doc Secret vexa-vexa-secrets "$RENDER")"
tb "the MCP Deployment is rendered by default" '[ -n "$mcp_dep" ] && grep -q "containerPort: 8010" <<< "$mcp_dep"'
tb "the MCP Service fronts it on 8010" 'grep -q "port: 8010" <<< "$mcp_svc" && grep -q "app.kubernetes.io/component: mcp" <<< "$mcp_svc"'
tb "the gateway relays /mcp to the MCP Service" '[ "$(envval MCP_URL "$gw_dep")" = "\"http://vexa-vexa-mcp:8010\"" ]'
tb "identity (admin-api) holds the delegation key" 'grep -A4 "name: VEXA_MCP_DELEGATION_SECRET" <<< "$ad_dep" | has "name: vexa-vexa-secrets"'
tb "the chart Secret carries a generated delegation secret" 'grep -qE "^  VEXA_MCP_DELEGATION_SECRET: \"[A-Za-z0-9]{32,}\"" <<< "$sec"'
tb "the MCP admits only the release's own Pods, never a spawned workload" '! grep -q "runtime.managed" <<< "$m_np"'
tb "the MCP runs unprivileged by default (uid 10001, no escalation, caps dropped)" 'grep -q "runAsUser: 10001" <<< "$mcp_dep" && grep -q "allowPrivilegeEscalation: false" <<< "$mcp_dep"'
ocp="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set global.securityContext.deliver=false)"
tb "OpenShift (deliver=false): the MCP Pod names no uid, so restricted-v2 assigns one" '! grep -qE "securityContext|runAsUser" <<< "$(doc Deployment vexa-vexa-mcp "$ocp")"'
nomcp="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set mcp.enabled=false)"
tb "mcp.enabled=false: no MCP" '[ -z "$(doc Deployment vexa-vexa-mcp "$nomcp")" ]'
[ "$tb_ok" -eq 1 ] && echo "  OK: the MCP server is wired end to end on Helm"


# ── EVERY RELEASE IMAGE FALLS BACK TO v<appVersion> (10-J / PROD-READINESS S3) ──────────────────────
# An image whose tag is empty in every value would render `repo:`, which no kubelet can pull.
img_all="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" 2>&1)"
tb "no rendered image ends in a bare ':' (an empty tag)" '! grep -nE "image: \"?[^\" ]+:\"?$" <<< "$img_all"'

# ── WHAT AN UPGRADE WOULD DELETE IS REFUSED, NOT DROPPED ────────────────────────────────────────────
refuse "flows.enabled from an earlier values file" "this chart runs no flows engine" -f "$CHART/values-test.yaml" --set flows.enabled=true
refuse "crm.enabled from an earlier values file" "this chart has no CRM" -f "$CHART/values-test.yaml" --set crm.enabled=true
refuse "adoptionPanel.enabled from an earlier values file" "this chart has no adoption panel" -f "$CHART/values-test.yaml" --set adoptionPanel.enabled=true
# The workspaces claim of an earlier release. No cluster here, so `lookup` answers nothing: the render
# stops, naming the claim and the one command, until the values say none or kept. With a cluster the
# claim is rendered again with the keep annotation (exercised on a live cluster, not here).
refuse "a render that cannot look for the workspaces claim" "kubectl -n vexa annotate pvc vexa-vexa-agent-workspaces helm.sh/resource-policy=keep" -f "$CHART/values-test.yaml" --set agentWorkspaces.claim=
refuse "an agentWorkspaces.claim that is neither none nor kept" "it takes none, kept or nothing" -f "$CHART/values-test.yaml" --set agentWorkspaces.claim=yes
tb "agentWorkspaces.claim=kept renders, and leaves the claim to its annotation" \
  '! grep -q agent-workspaces <<< "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set agentWorkspaces.claim=kept)"'

# ── THE REMOVED compat.* VALUES ─────────────────────────────────────────────────────────────────────
compat_def="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml")"
gw_c="$(doc Deployment vexa-vexa-gateway "$compat_def")"; ma_c="$(doc Deployment vexa-vexa-meeting-api "$compat_def")"
tb "no service is handed a removed compatibility key" \
  '! grep -qE "VEXA_WS_SCOPE_MODE|VEXA_WEBHOOK_STORED_URL_POLICY|VEXA_COLLECTOR_LEGACY_UNSIGNED_WINDOW_S" <<< "$compat_def"'
refuse "a values file that still sets compat.*" "changes-0-13-4-auth" -f "$CHART/values-test.yaml" --set compat.wsScopeMode=legacy
sx_def="$(doc Deployment vexa-vexa-meeting-api "$compat_def")"
sx_set="$(doc Deployment vexa-vexa-meeting-api "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set credentialBroker.botSigninExtraHosts='adfs.bank.example\,login.bank.okta.com')")"
tb "the sign-in browser's extra hosts are empty by default and reach meeting-api when set" \
  '[ "$(envval VEXA_BOT_SIGNIN_EXTRA_HOSTS "$sx_def")" = "\"\"" ] && [ "$(envval VEXA_BOT_SIGNIN_EXTRA_HOSTS "$sx_set")" = "\"adfs.bank.example,login.bank.okta.com\"" ]'
refuse "a wildcard sign-in host" "wildcards are not accepted" -f "$CHART/values-test.yaml" --set credentialBroker.botSigninExtraHosts='adfs.bank.example\,*.okta.bank.example'

# meeting-api and admin-api tell an external flows engine their facts, only when flows.apiUrl names it.
fl_on="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}")"
for svc in meeting-api admin-api; do
  d_on="$(doc Deployment "vexa-vexa-$svc" "$fl_on")"; d_off="$(doc Deployment "vexa-vexa-$svc" "$compat_def")"
  tb "flows.apiUrl set: $svc publishes to it" '[ "$(envval VEXA_FLOWS_API_URL "$d_on")" = "\"$FLOWS_URL\"" ]'
  tb "flows.apiUrl set: $svc presents the operator key from the named Secret" \
    'grep -A4 "name: VEXA_FLOWS_API_KEY$" <<< "$d_on" | has "name: flows-key" && grep -A4 "name: VEXA_FLOWS_API_KEY$" <<< "$d_on" | has "key: VEXA_FLOWS_API_KEY"'
  tb "flows.apiUrl unset (negative control): $svc has no flows edge" '! grep -qE "name: VEXA_FLOWS_API_(URL|KEY)$" <<< "$d_off"'
done
for svc in mcp gateway; do
  tb "flows.apiUrl set: $svc reads it; unset, it holds no FLOWS_API_URL" \
    '[ "$(envval FLOWS_API_URL "$(doc Deployment "vexa-vexa-$svc" "$fl_on")")" = "\"$FLOWS_URL\"" ] && ! grep -q "name: FLOWS_API_URL$" <<< "$(doc Deployment "vexa-vexa-$svc" "$compat_def")"'
done

# ── Production-shape options (prod-shape-0133): a hosted install runs this chart unpatched ──
echo "=== production-shape options ==="
PS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" \
  --set 'global.tolerations[0].key=vexa.ai/pool' --set 'global.tolerations[0].operator=Exists' \
  --set 'global.nodeSelector.vexa\.ai/pool=main' --set 'global.imagePullSecrets[0].name=pull' \
  --set 'gateway.deploymentAnnotations.argocd\.argoproj\.io/sync-wave=5' \
  --set runtime.backend=k8s --set runtime.botSandbox.installer.namespace=vexa-node-bootstrap)"
PSJ="$(python3 -c '
import sys, yaml, json
docs=[d for d in yaml.safe_load_all(sys.stdin) if d]
out={}
for d in docs:
  n=d["metadata"]["name"]; sp=d.get("spec",{}).get("template",{}).get("spec",{})
  out[n]={"kind":d["kind"],"ns":d["metadata"].get("namespace",""),"ann":d["metadata"].get("annotations") or {},
   "strategy":d.get("spec",{}).get("strategy"),"tol":bool(sp.get("tolerations")),"ns_sel":bool(sp.get("nodeSelector")),
   "pull":[x["name"] for x in sp.get("imagePullSecrets",[])],
   "env":[e["name"] for c in sp.get("containers",[]) for e in c.get("env",[])]}
print(json.dumps(out))' <<< "$PS")"
q() { python3 -c "import json,sys; o=json.loads(sys.argv[1]); print($2)" "$PSJ"; }
for c in admin-api meeting-api; do
  tb "$c takes global tolerations, nodeSelector and pull secrets" "[ \"\$(q x \"o['vexa-vexa-$c']['tol'] and o['vexa-vexa-$c']['ns_sel'] and o['vexa-vexa-$c']['pull']==['pull']\")\" = True ]"
done
tb "gateway Deployment carries gateway.deploymentAnnotations" "[ \"\$(q x \"o['vexa-vexa-gateway']['ann'].get('argocd.argoproj.io/sync-wave')\")\" = 5 ]"
tb "the seccomp installer renders into installer.namespace" "[ \"\$(q x \"o['vexa-vexa-bot-seccomp']['ns']\")\" = vexa-node-bootstrap ]"
DEF="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/gateway/deployment.yaml)"
tb "no annotations block on the gateway Deployment by default" '! awk "/^metadata:/{m=1} /^spec:/{m=0} m" <<< "$DEF" | has "^  annotations:"'

BS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set meetingApi.botS3ExistingSecret=bot-s3 --show-only templates/meeting-api/deployment.yaml)"
tb "meetingApi.botS3ExistingSecret reads the bots' S3 pair from a Secret" 'grep -A3 "name: BOT_S3_ACCESS_KEY" <<< "$BS" | has "name: \"bot-s3\""'

# OpenShift / multi-node profile (values-openshift.yaml). Measured on a three-node cluster with
# restricted Pod Security: the hostPath seccomp installer is refused there. The profile carries the
# values that install.
OS_PROFILE="$CHART/values-openshift.yaml"
tb "the chart ships an OpenShift / multi-node profile" '[ -f "$OS_PROFILE" ]'
if [ -f "$OS_PROFILE" ]; then
  R_OS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -f "$OS_PROFILE")"
  tb "profile: no hostPath seccomp installer DaemonSet" '! grep -q "component: bot-seccomp" <<< "$R_OS"'
  tb "profile: bot Pods still name the Localhost profile" '[ "$(envval RUNTIME_K8S_BOT_SECCOMP_PROFILE "$R_OS")" = "\"vexa/seccomp-userns.json\"" ]'
  tb "profile: the chart delivers no securityContext (restricted-v2 injects it)" '! grep -q "runAsUser: 10001" <<< "$R_OS"'
fi

# In-chart databases: a startup probe holds liveness off through a slow first start (postgres initdb,
# redis AOF replay), so a loaded node does not kill the server mid-initialisation; no probe on them
# times out in under 5 s.
PGS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/stores/postgres-statefulset.yaml)"
RDS="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/stores/redis-deployment.yaml)"
startup_budget() { awk '/startupProbe:/{f=1} f&&/periodSeconds:/{p=$2} f&&/failureThreshold:/{print p*$2; exit}' <<< "$1"; }
min_timeout() { grep -E '^[[:space:]]+timeoutSeconds:' <<< "$1" | awk '{print $2}' | sort -n | sed -n 1p; }
tb "postgres has a pg_isready startup probe" 'grep -A3 "startupProbe:" <<< "$PGS" | has pg_isready'
tb "postgres startup budget covers initdb on a loaded node (>= 300 s)" '[ "$(startup_budget "$PGS")" -ge 300 ]'
tb "postgres liveness has no initialDelay race and a >= 5 s timeout" '! grep -q initialDelaySeconds <<< "$PGS" && [ "$(grep -c timeoutSeconds <<< "$PGS")" -eq 3 ] && [ "$(min_timeout "$PGS")" -ge 5 ]'
tb "redis has a startup probe with a >= 300 s budget" 'grep -q "startupProbe:" <<< "$RDS" && [ "$(startup_budget "$RDS")" -ge 300 ]'
tb "redis probes time out in >= 5 s" '[ "$(grep -c timeoutSeconds <<< "$RDS")" -eq 3 ] && [ "$(min_timeout "$RDS")" -ge 5 ]'
tb "postgres.probes is operator-tunable" '[ "$(startup_budget "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set postgres.probes.startup.failureThreshold=120 --show-only templates/stores/postgres-statefulset.yaml)")" -eq 1200 ]'

# Corporate TLS inspection (global.extraCA). Unset renders nothing new; set, every Vexa Deployment and
# Job writes image bundle + operator PEM into an emptyDir before the app starts and points every
# runtime's trust env at it, and the runtime hands the same to the Pods it spawns.
XCA_FULL=(--set dashboard.enabled=true,migrations.enabled=true)
xca_check() { python3 -c '
import sys, json, yaml
mode = sys.argv[1]; docs = [d for d in yaml.safe_load_all(sys.stdin) if d]
infra = {"redis", "postgres", "pgbouncer", "livekit", "install"}
seen, names = 0, set()
for d in docs:
    if d["kind"] not in ("Deployment", "Job", "StatefulSet"): continue
    sp = d["spec"]["template"]["spec"]
    for c in sp["containers"]:
        if c["name"] in infra: continue
        seen += 1
        names.add(c["name"])
        env = {e["name"]: e.get("value") for e in c.get("env", [])}
        inits = sp.get("initContainers", [])
        if mode == "off":
            assert not any(i["name"] == "vexa-ca-bundle" for i in inits), d["metadata"]["name"]
            assert "SSL_CERT_FILE" not in env and "vexa-extra-ca" not in str(sp.get("volumes")), d["metadata"]["name"]
            continue
        n = d["metadata"]["name"]
        assert inits and inits[0]["name"] == "vexa-ca-bundle", n
        vols = {v["name"]: v for v in sp["volumes"]}
        assert "emptyDir" in vols["vexa-ca-bundle"], n
        src = vols["vexa-extra-ca"].get("configMap") or vols["vexa-extra-ca"].get("secret")
        assert src["items"] == [{"key": "root.pem", "path": "ca.crt"}], n
        m = {x["name"]: x for x in c["volumeMounts"]}
        assert m["vexa-ca-bundle"]["readOnly"] and m["vexa-extra-ca"]["readOnly"], n
        for k in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO"):
            assert env[k] == "/etc/vexa/ca-bundle/ca-bundle.crt", (n, k)
        assert env["NODE_EXTRA_CA_CERTS"] == "/etc/vexa/extra-ca/ca.crt", n
        assert ("AWS_CA_BUNDLE" in env) == (mode != "s3ca"), n
        sc = inits[0].get("securityContext")
        if mode == "osh":
            assert sc is None, n                      # restricted-v2 injects it
        else:
            assert sc["allowPrivilegeEscalation"] is False and "runAsUser" not in sc, n
        assert inits[0]["resources"]["limits"], n
        if c["name"] == "runtime":
            j = json.loads(env["RUNTIME_K8S_EXTRA_CA"])
            assert j["key"] == "root.pem" and j["awsCaBundle"] == (mode != "s3ca"), j
want = {"admin-api", "meeting-api", "gateway", "runtime", "mcp", "credential-broker", "dashboard", "migrations"}
assert want <= names, ("missing", want - names)
print("ok", seen, " ".join(sorted(names)))
' "$1"; }
X_OFF="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${XCA_FULL[@]}")"
tb "extraCA unset: no bundle writer, no CA volume, no trust env anywhere" 'xca_check off <<< "$X_OFF" >/dev/null'
X_ON="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${XCA_FULL[@]}" --set global.extraCA.configMap=corp-ca,global.extraCA.key=root.pem)"
tb "extraCA (configMap): every Vexa Deployment/Job bundles it and trusts it" 'xca_check on <<< "$X_ON" >/dev/null'
X_SEC="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${XCA_FULL[@]}" --set global.extraCA.secret=corp-ca,global.extraCA.key=root.pem)"
tb "extraCA (secret): the same from a Secret" 'xca_check on <<< "$X_SEC" >/dev/null && grep -q "secretName: \"corp-ca\"" <<< "$X_SEC"'
X_S3="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${XCA_FULL[@]}" --set global.extraCA.configMap=corp-ca,global.extraCA.key=root.pem,storage.s3.caBundle.configMapName=s3-ca)"
tb "extraCA leaves AWS_CA_BUNDLE to storage.s3.caBundle when that is set" 'xca_check s3ca <<< "$X_S3" >/dev/null'
X_OSH="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -f "$CHART/values-openshift.yaml" "${XCA_FULL[@]}" --set global.extraCA.configMap=corp-ca,global.extraCA.key=root.pem)"
tb "extraCA under the OpenShift profile: the bundle writer brings no securityContext of its own" 'xca_check osh <<< "$X_OSH" >/dev/null'
X_ADM="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/identity/deployment.yaml \
  --set adminApi.photos.existingSecret=vexa-photos-s3 \
  --set global.extraCA.configMap=corp-ca,global.extraCA.key=root.pem)"
tb "admin-api: extraCA sits beside its photo store under one volumes key and one volumeMounts key" 'python3 -c "
import sys, yaml
d = yaml.safe_load(sys.stdin); sp = d[\"spec\"][\"template\"][\"spec\"]; c = sp[\"containers\"][0]
vols = [v[\"name\"] for v in sp[\"volumes\"]]; mounts = [m[\"name\"] for m in c[\"volumeMounts\"]]
assert {\"vexa-extra-ca\", \"vexa-ca-bundle\", \"s3-client\"} <= set(vols) and len(vols) == len(set(vols)), vols
assert {\"vexa-extra-ca\", \"vexa-ca-bundle\", \"s3-client\"} <= set(mounts) and len(mounts) == len(set(mounts)), mounts
" <<< "$X_ADM" && [ "$(grep -c "^      volumes:" <<< "$X_ADM")" -eq 1 ]'
X_INJ="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -f "$CHART/values-openshift.yaml" --set global.extraCA.configMap=trusted-ca,global.extraCA.key=ca-bundle.crt --show-only templates/runtime/deployment.yaml)"
tb "extraCA from an OpenShift injected trusted-CA ConfigMap (key ca-bundle.crt) reaches the runtime and its spawned Pods" 'grep -q "key: \"ca-bundle.crt\", path: ca.crt" <<< "$X_INJ" && grep -A1 "name: RUNTIME_K8S_EXTRA_CA" <<< "$X_INJ" | has "ca-bundle.crt"'
tb "extraCA naming both a configMap and a secret is refused" '! helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set global.extraCA.configMap=a,global.extraCA.secret=b >/dev/null 2>&1'

SCR_ON="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/meeting-api/deployment.yaml)"
tb "calls.ownServers is off by default" 'grep -A1 "name: CALL_OWN_SERVERS$" <<< "$SCR_ON" | has -F "value: \"false\""'
tb "calls.transcribeSharedScreen by default: the shared screen is transcribed" 'grep -A1 "name: CALL_TRANSCRIBE_SHARED_SCREEN$" <<< "$SCR_ON" | has -F "value: \"true\""'
SCR_OFF="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/meeting-api/deployment.yaml --set meetingApi.calls.transcribeSharedScreen=false)"
tb "calls.transcribeSharedScreen=false (a boolean) renders \"false\"" 'grep -A1 "name: CALL_TRANSCRIBE_SHARED_SCREEN$" <<< "$SCR_OFF" | has -F "value: \"false\""'
# An external flows engine's one credential is VEXA_FLOWS_SERVICE_KEY, and it opens only the gateway's
# service door: a ClusterIP Service on 8002 that exists only with flows.apiUrl set, never a port on the
# public gateway Service, reachable only from networkPolicy.flows.peers.
DOOR_ON="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}")"
DOOR_OFF="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml")"
door_check() { python3 -c '
import sys, yaml
mode = sys.argv[1]; docs = [d for d in yaml.safe_load_all(sys.stdin) if d]
by = {(d["kind"], d["metadata"]["name"]): d for d in docs}
PEER = {"podSelector": {"matchLabels": {"app": "flows"}}}
door = by.get(("Service", "vexa-vexa-gateway-door"))
np = by.get(("NetworkPolicy", "vexa-vexa-gateway-door-ingress"))
gw = by[("Deployment", "vexa-vexa-gateway")]["spec"]["template"]["spec"]["containers"][0]
gw_env = {e["name"]: e for e in gw.get("env", [])}
gw_ports = {p["containerPort"] for p in gw.get("ports", [])}
def froms(name): return [f for r in by[("NetworkPolicy", name)]["spec"]["ingress"] for f in r.get("from", [])]
def tos(name): return [t for r in by[("NetworkPolicy", name)]["spec"]["egress"] for t in r.get("to", [])]
if mode == "off":
    assert door is None and np is None, "door rendered without flows.apiUrl"
    assert "VEXA_FLOWS_SERVICE_KEY" not in gw_env and 8002 not in gw_ports, "gateway serves a door without flows.apiUrl"
    assert PEER not in froms("vexa-vexa-credential-broker") and PEER not in tos("vexa-vexa-control-plane-egress")
elif mode == "service":
    assert door["spec"]["type"] == "ClusterIP", door["spec"].get("type")
    assert [p["port"] for p in door["spec"]["ports"]] == [8002], door["spec"]["ports"]
    assert door["spec"]["selector"]["app.kubernetes.io/component"] == "gateway", door["spec"]["selector"]
    pub = by[("Service", "vexa-vexa-gateway")]
    assert 8002 not in [p["port"] for p in pub["spec"]["ports"]], pub["spec"]["ports"]
    assert 8002 in gw_ports and gw_env["VEXA_FLOWS_SERVICE_KEY"]["valueFrom"]["secretKeyRef"]["key"] == "VEXA_FLOWS_SERVICE_KEY"
elif mode == "peers":
    assert froms("vexa-vexa-gateway-door-ingress") == [PEER], froms("vexa-vexa-gateway-door-ingress")
    assert [p["port"] for i in np["spec"]["ingress"] for p in i.get("ports", [])] == [8002], np["spec"]["ingress"]
    assert PEER not in froms("vexa-vexa-credential-broker"), froms("vexa-vexa-credential-broker")
    assert PEER in tos("vexa-vexa-control-plane-egress"), tos("vexa-vexa-control-plane-egress")
elif mode == "admin":
    comps = [v for f in froms("vexa-vexa-admin-api-ingress") for v in f["podSelector"]["matchExpressions"][0]["values"]]
    assert sorted(comps) == ["dashboard", "gateway", "mcp", "meeting-api"], comps
print("ok")
' "$@"; }
tb "flows door: gateway-door is a ClusterIP Service on 8002 only, the public gateway Service has no 8002, the gateway serves it with the flows key" 'door_check service <<< "$DOOR_ON" >/dev/null'
tb "flows door: networkPolicy.flows.peers, and nobody else, is admitted on 8002; the broker admits it and the chart's Pods may connect to it" 'door_check peers <<< "$DOOR_ON" >/dev/null'
tb "flows door (negative control): without flows.apiUrl no door Service, no door NetworkPolicy, no peer, and the gateway holds no flows key and no 8002 port" \
  'door_check off <<< "$DOOR_OFF" >/dev/null && helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set "networkPolicy.flows.peers[0].podSelector.matchLabels.app=flows" | door_check off >/dev/null'
tb "admin-api ingress admits its callers (gateway, dashboard, mcp, meeting-api), not every chart Pod" 'door_check admin <<< "$DOOR_ON" >/dev/null'
FSK_RE='^  VEXA_FLOWS_SERVICE_KEY: "[A-Za-z0-9]{32,}"$'
tb "the chart's Secret renders a generated VEXA_FLOWS_SERVICE_KEY" '[ "$(grep -cE "$FSK_RE" <<< "$DOOR_ON")" -eq 1 ]'
# subject-ticket.v1: each ticket producer signs with its OWN Ed25519 key — meeting-api (`meetings`), an
# external flows engine's mail intake (`mail`, mounted by the engine's own release). Each private key is
# a Secret kept through an uninstall, mounted by no other workload here; the gateway mounts only the
# public halves (a ConfigMap) for its service door. Nothing renders without flows.apiUrl.
st_check() { python3 -c '
import sys, yaml
mode = sys.argv[1]; docs = [d for d in yaml.safe_load_all(sys.stdin) if d]
by = {(d["kind"], d["metadata"]["name"]): d for d in docs}
SECRETS = {"meetings": "vexa-vexa-subject-ticket-meetings-key",
           "mail": "vexa-vexa-subject-ticket-mail-key"}
CM = "vexa-vexa-subject-ticket-verify-keys"
def pod(d):
    return d["spec"]["template"]["spec"] if d["kind"] in ("Deployment", "StatefulSet", "DaemonSet", "Job") else (
        d["spec"]["jobTemplate"]["spec"]["template"]["spec"] if d["kind"] == "CronJob" else None)
def mounts_of(name):  # workloads whose volumes name the Secret/ConfigMap
    out = set()
    for d in docs:
        sp = pod(d)
        if not sp: continue
        for v in sp.get("volumes") or []:
            if (v.get("secret") or {}).get("secretName") == name or (v.get("configMap") or {}).get("name") == name:
                out.add(d["metadata"]["name"].replace("vexa-vexa-", ""))
            for src in (v.get("projected") or {}).get("sources") or []:
                if (src.get("secret") or {}).get("name") == name or (src.get("configMap") or {}).get("name") == name:
                    out.add(d["metadata"]["name"].replace("vexa-vexa-", ""))
    return out
def ctr(dep, cname=None):
    cs = by[("Deployment", "vexa-vexa-" + dep)]["spec"]["template"]["spec"]["containers"]
    return [c for c in cs if c["name"] == (cname or dep)][0] if cname or len(cs) > 1 else cs[0]
def env(c): return {e["name"]: e.get("value") for e in c.get("env") or []}
def mpaths(c): return {m["name"]: m["mountPath"] for m in c.get("volumeMounts") or []}
if mode == "on":
    want_iss = sys.argv[2].split(",")
    for iss, name in SECRETS.items():
        sec = by.get(("Secret", name))
        if iss not in want_iss:
            assert sec is None, ("rendered without its producer", name); continue
        assert sec["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep", sec["metadata"]
        assert list(sec["data"]) == ["signing-key.pem"], list(sec["data"])
    cm = by[("ConfigMap", CM)]
    assert sorted(cm["data"]) == sorted(i + ".pem" for i in want_iss), sorted(cm["data"])
    holders = {"meetings": {"meeting-api"}, "mail": set()}
    for iss in want_iss:
        assert mounts_of(SECRETS[iss]) == holders[iss], (iss, mounts_of(SECRETS[iss]))
    assert mounts_of(CM) == {"gateway"}, mounts_of(CM)
    for dep in ("meeting-api",):
        c = ctr(dep)
        assert env(c)["VEXA_SUBJECT_TICKET_KEY_FILE"] == "/run/vexa-subject-ticket/key.pem", dep
        assert mpaths(c)["subject-ticket-key"] == "/run/vexa-subject-ticket", dep
    gw = ctr("gateway")
    assert env(gw)["VEXA_SUBJECT_TICKET_KEYS_DIR"] == "/run/vexa-subject-ticket-verify", env(gw)
    assert mpaths(gw)["subject-ticket-verify-keys"] == "/run/vexa-subject-ticket-verify", mpaths(gw)
    assert not any(mounts_of(n) & {"gateway"} for n in SECRETS.values()), "the gateway mounts a private ticket key"
elif mode == "off":
    assert not any(d["metadata"]["name"].startswith("vexa-vexa-subject-ticket") for d in docs), "a ticket object renders with flows off"
    assert "VEXA_SUBJECT_TICKET_KEYS_DIR" not in env(ctr("gateway"))
    for dep in ("meeting-api",):
        assert "subject-ticket" not in yaml.safe_dump(by[("Deployment", "vexa-vexa-" + dep)]), dep
print("ok")
' "$@"; }
st_pem() { awk -v k="  $2.pem: |" '$0==k{f=1;next} f&&/^    /{sub(/^    /,"");print;next} f{exit}' <<< "$1"; }  # st_pem <configmap doc> <issuer>
st_pair_ok() {  # st_pair_ok <render> <issuer>: the ConfigMap's <issuer>.pem IS that Secret's public half
  local priv pub derived tmp
  tmp="$(mktemp -d)"
  priv="$(awk '/^  signing-key.pem: /{print $2}' <<< "$(doc Secret "vexa-vexa-subject-ticket-$2-key" "$1")")"
  pub="$(st_pem "$(doc ConfigMap vexa-vexa-subject-ticket-verify-keys "$1")" "$2")"
  [ -n "$priv" ] && [ -n "$pub" ] || { rm -rf "$tmp"; return 1; }
  printf '%s' "$priv" | base64 -d > "$tmp/k" 2>/dev/null || printf '%s' "$priv" | base64 -D > "$tmp/k"
  openssl pkey -in "$tmp/k" -noout -text 2>/dev/null | has 'ED25519 Private-Key' || { rm -rf "$tmp"; return 1; }
  derived="$(openssl pkey -in "$tmp/k" -pubout 2>/dev/null)"
  rm -rf "$tmp"
  [ "$derived" = "$pub" ]
}
ST_ON="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}")"
if command -v openssl >/dev/null 2>&1; then
  tb "subject tickets: each producer's Secret is an Ed25519 key whose public half is the verify ConfigMap's <issuer>.pem" 'st_pair_ok "$ST_ON" meetings && st_pair_ok "$ST_ON" mail'
else
  echo "  SKIP: openssl not installed — subject ticket key pairs not cross-checked"
fi
tb "subject tickets: two Secrets kept through an uninstall, the meetings key mounted by meeting-api alone and the mail key by nothing here, the gateway mounts only the ConfigMap" 'st_check on meetings,mail <<< "$ST_ON" >/dev/null'
tb "subject tickets: the OpenShift profile renders them with flows on, wired the same way" \
  'helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" -f "$CHART/values-openshift.yaml" | st_check on meetings,mail >/dev/null'
tb "subject tickets (control): without flows.apiUrl nothing renders, the gateway has no keys dir, no producer mounts a key" 'st_check off <<< "$RENDER" >/dev/null'
if command -v openssl >/dev/null 2>&1; then
  NOT_ED="$(openssl genpkey -algorithm rsa -pkeyopt rsa_keygen_bits:2048 2>/dev/null)"
  st_rsa="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" --set-string subjectTickets.meetings.signingKey="$NOT_ED" 2>&1 || true)"
  tb "subjectTickets.<issuer>.signingKey that is not Ed25519 (RSA) refuses the render, naming the fix" 'grep -q "subjectTickets.meetings.signingKey must be an Ed25519 private key" <<< "$st_rsa" && grep -q "openssl genpkey -algorithm ed25519" <<< "$st_rsa"'
  OWN_PUB="$(openssl genpkey -algorithm ed25519 2>/dev/null | openssl pkey -pubout 2>/dev/null)"
  st_nopub="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" --set subjectTickets.mail.existingSecret=my-mail-key 2>&1 || true)"
  st_ext="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" --set subjectTickets.mail.existingSecret=my-mail-key --set-string subjectTickets.mail.publicKey="$OWN_PUB")"
  tb "subjectTickets.<issuer>.existingSecret: refused without publicKey; with it no generated Secret, the ConfigMap carries the given key" 'grep -q "subjectTickets.mail.publicKey is required with subjectTickets.mail.existingSecret" <<< "$st_nopub" && [ -z "$(doc Secret vexa-vexa-subject-ticket-mail-key "$st_ext")" ] && [ "$(st_pem "$(doc ConfigMap vexa-vexa-subject-ticket-verify-keys "$st_ext")" mail)" = "$OWN_PUB" ]'
  ST_PIN="$(openssl genpkey -algorithm ed25519 2>/dev/null)"
  st_a="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" --set-string subjectTickets.meetings.signingKey="$ST_PIN" --show-only templates/subject-ticket-keys.yaml)"
  st_b="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" --set-string subjectTickets.meetings.signingKey="$ST_PIN" --show-only templates/subject-ticket-keys.yaml)"
  tb "subjectTickets.<issuer>.signingKey pins the pair across renders (helm template / GitOps)" '[ -n "$(st_pem "$(doc ConfigMap vexa-vexa-subject-ticket-verify-keys "$st_a")" meetings)" ] && [ "$(st_pem "$(doc ConfigMap vexa-vexa-subject-ticket-verify-keys "$st_a")" meetings)" = "$(st_pem "$(doc ConfigMap vexa-vexa-subject-ticket-verify-keys "$st_b")" meetings)" ] && [ "$(st_pem "$(doc ConfigMap vexa-vexa-subject-ticket-verify-keys "$st_a")" meetings)" = "$(printf "%s\n" "$ST_PIN" | openssl pkey -pubout 2>/dev/null)" ]'
  unset NOT_ED OWN_PUB ST_PIN
fi
# P24: the runtime on the k8s backend only calls the API server, so it runs as the chart's
# unprivileged uid (the image's USER); the docker backend asks for uid 0 to open the engine's socket, and the
# OpenShift profile leaves every context to the SCC.
RT_POD() { awk 'BEGIN{RS="\n---\n"} /kind: Deployment/ && /component: runtime\n/' | awk '/^    spec:/{p=1} p && /^      securityContext:/{s=1; next} s && /^        /{print; next} s{exit}'; }
tb "runtime (k8s backend, the default) runs as uid 10001, non-root" \
  'ctx="$(RT_POD <<< "$RENDER")"; grep -qx "        runAsNonRoot: true" <<< "$ctx" && grep -qx "        runAsUser: 10001" <<< "$ctx"'
tb "runtime (control): the docker backend asks for root (the image's USER is 10001)" \
  'ctx="$(RT_POD <<< "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.backend=docker)")"; ! has runAsNonRoot <<< "$ctx" && grep -qx "        runAsUser: 0" <<< "$ctx"'
tb "runtime (docker backend): uid and gid 0 win over a global podSecurityContext uid/gid" \
  'ctx="$(RT_POD <<< "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.backend=docker --set global.podSecurityContext.runAsUser=1234 --set global.podSecurityContext.runAsGroup=1234)")"; grep -qx "        runAsUser: 0" <<< "$ctx" && grep -qx "        runAsGroup: 0" <<< "$ctx" && grep -qx "          type: RuntimeDefault" <<< "$ctx"'
tb "runtime (docker backend): a global runAsNonRoot fails the render and names the conflict" \
  'out="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.backend=docker --set global.podSecurityContext.runAsNonRoot=true 2>&1)"; [ $? -ne 0 ] && grep -q "global.podSecurityContext.runAsNonRoot is true" <<< "$out"'
RT_K8S_MIXED="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.backend=K8s)"
tb "runtime: backend K8s (any case) is the k8s backend: non-root uid 10001, its ServiceAccount, RUNTIME_BACKEND=k8s" \
  'ctx="$(RT_POD <<< "$RT_K8S_MIXED")"; grep -qx "        runAsNonRoot: true" <<< "$ctx" && grep -qx "        runAsUser: 10001" <<< "$ctx" && grep -q "serviceAccountName: vexa-vexa-runtime" <<< "$RT_K8S_MIXED" && grep -A1 "name: RUNTIME_BACKEND" <<< "$RT_K8S_MIXED" | grep -q "value: \"k8s\""'
tb "runtime: a backend that is neither k8s nor docker fails the render" \
  'out="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set runtime.backend=podman 2>&1)"; [ $? -ne 0 ] && grep -q "runtime.backend must be k8s or docker" <<< "$out"'
tb "runtime: the OpenShift profile renders no runtime securityContext" \
  '[ -z "$(RT_POD <<< "$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -f "$CHART/values-openshift.yaml")")" ]'
# P24 / K5: every Pod the chart renders, with every optional component on, runs under a seccomp
# profile (RuntimeDefault, or the bots' Localhost one), as Pod Security `restricted` requires; the
# third-party datastores take the profile and nothing else; OpenShift (deliver: false) renders none.
ALL_ON=(-f "$CHART/values-test.yaml" "${FL[@]}"
  --set dashboard.enabled=true --set livekit.enabled=true --set livekit.url=wss://calls.example
  --set migrations.enabled=true --set pgbouncer.enabled=true)
seccomp_check() { python3 -c '
import sys, yaml
mode = sys.argv[1]
bad, n = [], 0
for d in yaml.safe_load_all(sys.stdin):
    if not d or d.get("kind") not in ("Deployment", "StatefulSet", "DaemonSet", "Job"): continue
    spec = d["spec"]["template"]["spec"]; n += 1
    psc = spec.get("securityContext") or {}
    if mode == "none":
        if psc: bad.append(d["metadata"]["name"])
        continue
    pod = (psc.get("seccompProfile") or {}).get("type")
    cs = spec.get("containers", []) + spec.get("initContainers", [])
    ok = pod in ("RuntimeDefault", "Localhost") or all(((c.get("securityContext") or {}).get("seccompProfile") or {}).get("type") in ("RuntimeDefault", "Localhost") for c in cs)
    if not ok: bad.append(d["metadata"]["name"])
    if mode == "datastores" and d["metadata"]["name"].rsplit("-", 1)[-1] in ("postgres", "redis", "pgbouncer") and set(psc) != {"seccompProfile"}:
        bad.append(d["metadata"]["name"] + " (more than the profile)")
if bad or not n: print(bad); sys.exit(1)
print(n)
' "$1"; }
tb "K5: every chart Pod (all components on) runs under a seccomp profile" \
  'helm template vexa "$CHART" -n vexa "${ALL_ON[@]}" | seccomp_check all >/dev/null'
tb "K5: postgres, redis and pgbouncer take the seccomp profile and no uid, even when global.podSecurityContext sets one" \
  'helm template vexa "$CHART" -n vexa "${ALL_ON[@]}" --set global.podSecurityContext.runAsUser=1234 | seccomp_check datastores >/dev/null'
tb "K5 (control): the OpenShift profile renders no pod securityContext at all" \
  'helm template vexa "$CHART" -n vexa "${ALL_ON[@]}" -f "$CHART/values-openshift.yaml" | seccomp_check none >/dev/null'
# P24 / N4: name resolution goes to the cluster DNS Pods only (networkPolicy.dns), never to any
# address on port 53; OpenShift's DNS Pods are selected on 5353 as well.
dns_check() { python3 -c '
import sys, yaml
want_ns, want_ports = sys.argv[1], sorted(int(p) for p in sys.argv[2].split(","))
bad, n = [], 0
for d in yaml.safe_load_all(sys.stdin):
    if not d or d.get("kind") != "NetworkPolicy": continue
    for r in d["spec"].get("egress") or []:
        ports = sorted({p.get("port") for p in r.get("ports") or []} & {53, 5353})
        if not ports: continue
        n += 1
        peers = r.get("to") or []
        ns = [((p.get("namespaceSelector") or {}).get("matchLabels") or {}).get("kubernetes.io/metadata.name") for p in peers]
        if want_ns == "any":
            if peers: bad.append(d["metadata"]["name"])
        elif not peers or ns != [want_ns] or ports != want_ports or any("ipBlock" in p for p in peers):
            bad.append(d["metadata"]["name"])
if bad or n != 2: print(n, bad); sys.exit(1)      # control-plane-egress and bot-egress
' "$1" "$2"; }
tb "N4: every DNS egress rule (control plane, bots) goes to kube-dns in kube-system on 53 only" \
  'helm template vexa "$CHART" -n vexa "${ALL_ON[@]}" | dns_check kube-system 53'
tb "N4: the OpenShift profile sends DNS to openshift-dns on 53 and 5353" \
  'helm template vexa "$CHART" -n vexa "${ALL_ON[@]}" -f "$CHART/values-openshift.yaml" | dns_check openshift-dns 53,5353'
tb "N4 (control): networkPolicy.dns.to=null allows the DNS ports to any address" \
  'helm template vexa "$CHART" -n vexa "${ALL_ON[@]}" --set networkPolicy.dns.to=null | dns_check any 53'
# P24 / N3: the control plane reaches DNS, the chart's Pods and the endpoints the values declare,
# each on its own port; nothing is open on every port, and only the runtime and the hook reach the
# API server. networkPolicy.controlPlane.anyAddress restores the old open rule.
cp_check() { python3 -c '
import sys, yaml
mode = sys.argv[1]
by = {(d["kind"], d["metadata"]["name"]): d for d in yaml.safe_load_all(sys.stdin) if d}
cp = by[("NetworkPolicy", "vexa-vexa-control-plane-egress")]["spec"]["egress"]
api = by.get(("NetworkPolicy", "vexa-vexa-api-server-egress"))
def blocks(r): return [t["ipBlock"]["cidr"] for t in r.get("to", []) if "ipBlock" in t]
def ports(r): return sorted(p["port"] for p in r.get("ports", []))
ip_rules = [(blocks(r), ports(r)) for r in cp if blocks(r)]
if mode == "open":
    assert ([b for b, p in ip_rules if not p] == [["0.0.0.0/0", "::/0"]]) and api is None, (ip_rules, api)
    sys.exit(0)
assert all(p for b, p in ip_rules), ("an ipBlock rule open on every port", ip_rules)
if mode == "default":
    assert ip_rules == [(["0.0.0.0/0", "::/0"], [7070])], ip_rules            # the object store only
    sel = api["spec"]["podSelector"]["matchExpressions"][0]
    assert sel["operator"] == "In" and sel["values"] == ["runtime", "postgres-password"], sel
    assert [(blocks(r), ports(r)) for r in api["spec"]["egress"]] == [(["0.0.0.0/0", "::/0"], [443, 6443])]
elif mode == "declared":
    assert ip_rules == [(["203.0.113.10/32"], [443]), (["198.51.100.0/24"], [25, 587]),
                        (["10.20.0.5/32"], [6432]), (["10.20.0.9/32"], [6380]), (["10.30.0.0/16"], [9000])], ip_rules
    assert [(blocks(r), ports(r)) for r in api["spec"]["egress"]] == [(["172.20.0.1/32"], [443, 6443])]
' "$1"; }
CPD=(--set "networkPolicy.controlPlane.egress[0].cidr=203.0.113.10/32" --set "networkPolicy.controlPlane.egress[0].ports={443}"
  --set "networkPolicy.controlPlane.egress[1].cidr=198.51.100.0/24" --set "networkPolicy.controlPlane.egress[1].ports={587,25}"
  --set postgres.enabled=false --set database.host=db.example.internal --set database.port=6432 --set "networkPolicy.controlPlane.databaseEgress={10.20.0.5/32}"
  --set redis.enabled=false --set redisConfig.url=redis://redis.example.internal:6380/0 --set redisConfig.port=6380 --set "networkPolicy.controlPlane.redisEgress={10.20.0.9/32}"
  --set storage.s3.endpoint=https://s3.example.internal:9000 --set "networkPolicy.controlPlane.storageEgress={10.30.0.0/16}"
  --set "networkPolicy.controlPlane.apiServer.cidrs={172.20.0.1/32}")
tb "N3: by default the control plane reaches the object store on its port and nothing else outside the cluster; only the runtime and the hook reach the API server (443, 6443)" \
  'helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" | cp_check default'
tb "N3: declared endpoints (egress, database, redis, object store, API server) render as CIDRs on their own ports" \
  'helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${CPD[@]}" | cp_check declared'
tb "N3: an egress entry without ports is refused" \
  '! helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set "networkPolicy.controlPlane.egress[0].cidr=203.0.113.10/32" >/dev/null 2>&1'
tb "N3 (control): networkPolicy.controlPlane.anyAddress=true renders the open rule and no API-server policy" \
  'helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set networkPolicy.controlPlane.anyAddress=true | cp_check open'
# fullnameOverride=vexa names the admin-api Service vexa-admin-api, and Kubernetes' service-link env
# would hand every Pod VEXA_ADMIN_API_PORT=tcp://… — the services' own VEXA_* settings. No Pod gets them.
SL="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --set fullnameOverride=vexa "${FL[@]}" \
  --set livekit.enabled=true --set livekit.url=wss://calls.example --set dashboard.enabled=true \
  --set migrations.enabled=true --set migrations.image.repository=vexaai/vexa-admin-api)"
tb "no Pod template takes service-link env (enableServiceLinks: false on every workload)" \
  'python3 -c "import sys,yaml; w=[d for d in yaml.safe_load_all(sys.stdin) if d and d[\"kind\"] in (\"Deployment\",\"StatefulSet\",\"DaemonSet\",\"Job\")]; bad=[d[\"metadata\"][\"name\"] for d in w if d[\"spec\"][\"template\"][\"spec\"].get(\"enableServiceLinks\") is not False]; want={\"vexa-\"+c for c in \"admin-api meeting-api gateway runtime mcp credential-broker dashboard redis livekit postgres\".split()}; names={d[\"metadata\"][\"name\"] for d in w}; lost=sorted(want-names); jobs=[d for d in w if d[\"kind\"]==\"Job\"]; print(len(w), bad, lost); sys.exit(1 if bad or lost or not jobs else 0)" <<< "$SL" >/dev/null'
# A changed operator value in a chart-rendered Secret rolls the Pods that read it (checksum/* on the
# pod template), and a render with the same values rolls nothing — generated secrets are random in
# every `helm template`, so they are never hashed.
ck() { helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${FL[@]}" \
  --set livekit.enabled=true --set livekit.url=wss://calls.example --set dashboard.enabled=true "$@"; }
CK_A="$(ck)"; CK_B="$(ck)"; CK_KEY="$(ck --set secrets.transcriptionServiceToken=rotated-token)"
CK_REDIS="$(ck --set secrets.redisPassword=0123456789abcdef0123456789abcdef-rotated)"
CK_PY='import sys, yaml
def ann(path):
    out = {}
    for d in yaml.safe_load_all(open(path)):
        if d and d["kind"] in ("Deployment", "StatefulSet"):
            a = d["spec"]["template"]["metadata"].get("annotations") or {}
            out[d["metadata"]["name"]] = {k: v for k, v in a.items() if k.startswith("checksum/")}
    return out
mode, a, b = sys.argv[1], ann(sys.argv[2]), ann(sys.argv[3])
moved = sorted(n for n in a if a[n] != b.get(n))
want = set(sys.argv[4].split(",")) if len(sys.argv) > 4 and sys.argv[4] else set()
print(mode, moved)
if mode == "same": sys.exit(1 if moved else 0)
sys.exit(0 if want <= set(moved) and not (set(moved) & set(sys.argv[5].split(","))) else 1)'
ckf="$(mktemp -d)"; trap 'rm -rf "$ckf"' EXIT
for v in A B KEY REDIS; do eval "printf '%s\n' \"\$CK_$v\"" > "$ckf/$v.yaml"; done
tb "the same values render the same checksums twice (generated secrets are not hashed)" \
  'python3 -c "$CK_PY" same "$ckf/A.yaml" "$ckf/B.yaml" >/dev/null'
tb "a changed secrets.transcriptionServiceToken rolls meeting-api and the dashboard — not redis or the credential broker" \
  'python3 -c "$CK_PY" moved "$ckf/A.yaml" "$ckf/KEY.yaml" vexa-vexa-meeting-api,vexa-vexa-dashboard vexa-vexa-redis,vexa-vexa-credential-broker >/dev/null'
tb "a changed secrets.redisPassword rolls redis and its clients, and not livekit" \
  'python3 -c "$CK_PY" moved "$ckf/A.yaml" "$ckf/REDIS.yaml" vexa-vexa-redis,vexa-vexa-meeting-api vexa-vexa-livekit >/dev/null'
tb "every Deployment that reads the chart Secret carries checksum/secrets" \
  'python3 -c "import sys,yaml; ds=[d for d in yaml.safe_load_all(open(sys.argv[1])) if d and d[\"kind\"]==\"Deployment\"]; uses=[d for d in ds if \"name: vexa-vexa-secrets\" in yaml.safe_dump(d[\"spec\"][\"template\"][\"spec\"])]; bad=[d[\"metadata\"][\"name\"] for d in uses if \"checksum/secrets\" not in (d[\"spec\"][\"template\"][\"metadata\"].get(\"annotations\") or {})]; names=sorted(d[\"metadata\"][\"name\"][10:] for d in uses); print(names, bad); sys.exit(1 if bad or names!=\"admin-api dashboard gateway livekit meeting-api redis runtime\".split() else 0)" "$ckf/A.yaml" >/dev/null'
# The subject-ticket keys are files their holders read once at start: a pinned
# subjectTickets.<issuer>.signingKey that changes rolls that producer and the gateway, and no other producer.
if command -v openssl >/dev/null 2>&1; then
  CK_TK="$(ck --set-string subjectTickets.meetings.signingKey="$(openssl genpkey -algorithm ed25519 2>/dev/null)")"
  printf '%s\n' "$CK_TK" > "$ckf/TK.yaml"
  tb "a changed subjectTickets.meetings.signingKey rolls meeting-api and the gateway, not admin-api" \
    'python3 -c "$CK_PY" moved "$ckf/A.yaml" "$ckf/TK.yaml" vexa-vexa-meeting-api,vexa-vexa-gateway vexa-vexa-admin-api >/dev/null'
fi
# ── system pods leave a lost node; bots never do (global.systemPods.nodeLossTolerationSeconds) ──
# Every system pod that carries global.tolerations also carries the NoExecute not-ready/unreachable
# pair at the configured seconds; spawned bot Pods (the runtime's RUNTIME_K8S_*
# tolerations env and the bot-seccomp DaemonSet) carry none; empty renders no tolerationSeconds at all.
echo "=== gate:helm — system pods tolerate node loss; bots never do ==="
NL_ARGS=(--set livekit.enabled=true --set livekit.url=wss://calls.example --set dashboard.enabled=true
  --set runtime.botSandbox.enabled=true --set runtime.botSandbox.installer.enabled=true
  --set-json 'global.tolerations=[{"key":"pool","operator":"Equal","value":"main","effect":"NoSchedule"}]')
nlf="$(mktemp -d)"
helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${NL_ARGS[@]}" > "$nlf/off.yaml"
helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "${NL_ARGS[@]}" \
  --set global.systemPods.nodeLossTolerationSeconds=30 > "$nlf/on.yaml"
NL_PY='import json, sys, yaml
NL = {"node.kubernetes.io/not-ready", "node.kubernetes.io/unreachable"}
mode, path = sys.argv[1], sys.argv[2]
docs = [d for d in yaml.safe_load_all(open(path)) if d and d.get("kind")]
def spec(d):
    s = d.get("spec") or {}
    if d["kind"] == "CronJob": return s["jobTemplate"]["spec"]["template"]["spec"]
    if d["kind"] in ("Deployment", "StatefulSet", "DaemonSet", "Job"): return s["template"]["spec"]
bad, seen, bots = [], 0, 0
for d in docs:
    s = spec(d)
    if s is None: continue
    name, tols = d["metadata"]["name"], s.get("tolerations") or []
    nl = {t["key"]: t for t in tols if t.get("key") in NL}
    is_bot_ds = d["kind"] == "DaemonSet" and "seccomp" in name
    for c in s.get("containers") or []:
        for e in c.get("env") or []:
            if e.get("name", "").startswith("RUNTIME_K8S_") and e.get("name", "").endswith("TOLERATIONS"):
                bots += 1
                if {t.get("key") for t in json.loads(e.get("value") or "[]") or []} & NL:
                    bad.append("%s %s carries a node-loss key" % (name, e["name"]))
    if is_bot_ds:
        bots += 1
        if nl: bad.append(name + " (bot node DaemonSet) carries a node-loss toleration")
        continue
    if mode == "off":
        if any("tolerationSeconds" in t for t in tols): bad.append(name + " renders tolerationSeconds with the value empty")
        continue
    if not any(t.get("key") == "pool" for t in tols): continue   # not a global-scheduled pod
    seen += 1
    if set(nl) != NL or any(t.get("tolerationSeconds") != 30 or t.get("effect") != "NoExecute" or t.get("operator") != "Exists" for t in nl.values()):
        bad.append(name + " lacks the node-loss pair at 30s")
print(mode, "system pods:", seen, "bot surfaces:", bots, "bad:", bad)
sys.exit(1 if bad or (mode == "on" and seen < 8) or bots < 4 else 0)'
tb "value empty: no pod renders tolerationSeconds; bots carry no node-loss key" \
  'python3 -c "$NL_PY" off "$nlf/off.yaml"'
tb "value 30: every global-scheduled system pod carries both node-loss tolerations at 30s; bots none" \
  'python3 -c "$NL_PY" on "$nlf/on.yaml"'
rm -rf "$nlf"
# ── a disruption budget never blocks the drain of a node (one replica: maxUnavailable) ──
echo "=== gate:helm — disruption budgets follow the replica count ==="
PDB1="$(helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" -s templates/pdb.yaml \
  --set podDisruptionBudgets.meetingApi.enabled=true --set meetingApi.replicaCount=1 \
  --set podDisruptionBudgets.gateway.enabled=true --set gateway.replicaCount=2)"
tb "one replica: meeting-api's budget is maxUnavailable 1; two replicas: minAvailable 1 as configured" \
  'grep -A9 "component: meeting-api" <<< "$PDB1" | grep -q "maxUnavailable: 1" && grep -A9 "component: gateway" <<< "$PDB1" | grep -q "minAvailable: 1"'
# helm.sh/chart is a label: at most 63 characters, and the last one alphanumeric. A long chart version is
# cut to fit, wherever the cut lands; one that fits is rendered whole.
chart_label() {  # chart_label <version>
  rm -rf "$ckf/chart"; cp -R "$CHART" "$ckf/chart"
  sed -i.bak "s/^version:.*/version: $1/" "$ckf/chart/Chart.yaml"
  helm template vexa "$ckf/chart" -n vexa -f "$CHART/values-test.yaml" --show-only templates/runtime/rbac.yaml \
    | sed -n 's/^ *helm\.sh\/chart: *//p' | tr -d '"' | sort -u
}
PRE="$(printf 'a%.0s' $(seq 1 47))"   # vexa-1.2.3-rc.<47 a's> is 61 characters
tb "a chart version that fits is in the label whole" '[ "$(chart_label 1.2.3-rc.1+build.5)" = "vexa-1.2.3-rc.1_build.5" ]'
for v in "1.2.3-rc.${PRE}aaaaaaaa" "1.2.3-rc.${PRE}a-b" "1.2.3-rc.${PRE}a.bcd" "1.2.3-rc.${PRE}a+bcd" "1.2.3-rc.${PRE}--b"; do
  tb "helm.sh/chart is a valid label for version $v" \
    'chart_label "$v" | has -E "^[A-Za-z0-9]([A-Za-z0-9._-]{0,61}[A-Za-z0-9])?$"'
done
# Bot speech: off until runtime.tts names a server, and its credential only ever comes from a Secret.
printf '%s\n' "$(ck --set runtime.tts.serviceUrl=http://tts:8880 --set runtime.tts.voice=af_bella --set runtime.tts.existingSecret=my-tts)" > "$ckf/TTS.yaml"
tb "no runtime.tts → an empty TTS_SERVICE_URL and no TTS_API_TOKEN" \
  '[ "$(envval TTS_SERVICE_URL "$CK_A")" = "\"\"" ] && ! grep -q "name: TTS_API_TOKEN" "$ckf/A.yaml"'
tb "bots may speak only with runtime.tts.serviceUrl" \
  '[ "$(envval VEXA_BOT_VOICE "$CK_A")" = "\"\"" ] && [ "$(envval VEXA_BOT_VOICE "$(cat "$ckf/TTS.yaml")")" = "\"true\"" ]'
tb "runtime.tts reaches the runtime, the token by Secret reference" \
  '[ "$(envval TTS_SERVICE_URL "$(cat "$ckf/TTS.yaml")")" = "\"http://tts:8880\"" ] && grep -A4 "name: TTS_API_TOKEN" "$ckf/TTS.yaml" | grep -q "name: \"my-tts\""'
# The operator's list of trusted bundle keys: one named ConfigMap, and nothing at all when none is named.
ck --set runtime.botKeysConfigMap=my-bot-keys > "$ckf/KEYS.yaml"
tb "no runtime.botKeysConfigMap: no setting and no right to read a ConfigMap" \
  '! grep -qE "RUNTIME_K8S_BOT_KEYS_CONFIGMAP|\"configmaps\"" "$ckf/A.yaml"'
tb "runtime.botKeysConfigMap names the ConfigMap to the runtime" \
  '[ "$(envval RUNTIME_K8S_BOT_KEYS_CONFIGMAP "$(cat "$ckf/KEYS.yaml")")" = "\"my-bot-keys\"" ]'
tb "the runtime may get that one ConfigMap and do nothing else with any" \
  '[ "$(grep -A2 "resources: .\"configmaps\"" "$ckf/KEYS.yaml" | tr -s " \n" " ")" = " resources: [\"configmaps\"] resourceNames: [\"my-bot-keys\"] verbs: [\"get\"] " ]'
# Every module and every path the chart starts or copies out of an image is in that image.
# The password job is rendered by a copy of the chart, as above: the chart itself makes it on an upgrade only.
cp -R "$CHART" "$ckf/chart"
printf '{{ include "vexa.postgresPasswordHook" . }}\n' > "$ckf/chart/templates/zz-render-postgres-password-hook.yaml"
IMG_ALL="$(helm template vexa "$ckf/chart" -n vexa -f "$CHART/values-test.yaml" --set runtime.botSandbox.enabled=true --set runtime.botSandbox.installer.enabled=true)"
tb "every module and path the chart runs is in its image" \
  'python3 "$HELM_DIR/tests/image_paths.py" <<< "$IMG_ALL"'
tb "the check sees the password job and the seccomp installer" \
  'grep -q "vexa_runtime.ops.pg_password_rotate" <<< "$IMG_ALL" && grep -q "cp /app/vexa_runtime/" <<< "$IMG_ALL"'
tb "a module the image does not have fails the check" \
  '! sed "s/vexa_runtime.ops.pg_password_rotate/runtime_gone.pg_password_rotate/" <<< "$IMG_ALL" | python3 "$HELM_DIR/tests/image_paths.py" >/dev/null'
tb "a path the image does not have fails the check" \
  '! sed "s#/app/vexa_runtime/backends#/app/src/backends#" <<< "$IMG_ALL" | python3 "$HELM_DIR/tests/image_paths.py" >/dev/null'
# GET /version answers the release the chart names, whatever tag the images carry.
VER_OUT="$(ck --set global.imageTag=vOTHER)"
APP_VER="$(sed -n 's/^appVersion: *"\(.*\)"$/\1/p' "$CHART/Chart.yaml")"
tb "VEXA_VERSION is the chart's appVersion, not the image tag" \
  '[ -n "$APP_VER" ] && [ "$(envval VEXA_VERSION "$VER_OUT")" = "\"$APP_VER\"" ]'
tb "global.releaseVersion names the release" \
  '[ "$(envval VEXA_VERSION "$(ck --set global.releaseVersion=1.2.3)")" = "\"1.2.3\"" ]'
[ "$fail" -eq 0 ] && { echo "gate:helm PASS"; exit 0; } || { echo "gate:helm FAIL"; exit 1; }

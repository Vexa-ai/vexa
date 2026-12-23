#!/usr/bin/env bash
set -euo pipefail

HELM_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CHART="$HELM_DIR/charts/vexa"

if ! command -v helm >/dev/null 2>&1; then
  echo "SKIP: helm not installed"
  exit 0
fi

fail() { echo "FAIL: $*" >&2; exit 1; }
redis() {
  helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" --show-only templates/stores/redis-deployment.yaml "$@"
}
non_root=(--set redis.podSecurityContext.runAsNonRoot=true --set redis.podSecurityContext.runAsUser=999
          --set redis.podSecurityContext.fsGroup=1000)

echo "=== gate:helm-redis-security-context ==="

# The image's entrypoint starts as root and steps down with setpriv: without SETUID it cannot start.
default="$(redis)"
if grep -qE 'capabilities:|runAs' <<<"$default"; then
  fail "the default render takes capabilities or a uid from an image that starts as root"
fi
echo "  OK: the default leaves the image's root entrypoint its capabilities"

rendered="$(redis "${non_root[@]}")"
pod_spec="$(sed -n '/^    spec:/,/^      containers:/p' <<<"$rendered")"
container_spec="$(sed -n '/^        - name: redis$/,/^      volumes:/p' <<<"$rendered")"

[ "$(grep -c '^      securityContext:$' <<<"$pod_spec")" = 1 ] || fail "want one Redis pod securityContext"
grep -q '^        runAsNonRoot: true$' <<<"$pod_spec" || fail "Redis Pod is missing runAsNonRoot"
grep -q '^        runAsUser: 999$' <<<"$pod_spec" || fail "Redis Pod is missing runAsUser"
grep -q '^          type: RuntimeDefault$' <<<"$pod_spec" || fail "Redis Pod is missing seccompProfile"
grep -q '^          securityContext:$' <<<"$container_spec" || fail "Redis container is missing global.securityContext"
grep -q '^            allowPrivilegeEscalation: false$' <<<"$container_spec" || fail "Redis container is missing allowPrivilegeEscalation"
grep -qE '^ +- ALL$' <<<"$container_spec" || fail "Redis container is missing dropped capabilities"
if grep -q 'deliver' <<<"$rendered"; then fail "the chart's own switch is rendered as a Kubernetes field"; fi
echo "  OK: redis.podSecurityContext starts Redis as its own user with no capabilities"

if redis "${non_root[@]}" --set global.securityContext.deliver=false | grep -q 'securityContext:'; then
  fail "global.securityContext.deliver=false still renders a Redis securityContext"
fi
echo "  OK: global.securityContext.deliver=false renders none"
echo "gate:helm-redis-security-context PASS"

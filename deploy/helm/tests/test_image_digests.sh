#!/usr/bin/env bash
set -euo pipefail

HELM_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CHART="$HELM_DIR/charts/vexa"
DIGEST="sha256:$(printf 'a%.0s' {1..64})"

if ! command -v helm >/dev/null 2>&1; then
  echo "SKIP: helm not installed"
  exit 0
fi

fail() { echo "FAIL: $*" >&2; exit 1; }
render() { helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@"; }
expect_render_failure() {
  local label="$1"; shift
  if render "$@" >/dev/null 2>&1; then
    fail "$label rendered successfully"
  fi
  echo "  OK: $label fails closed"
}

echo "=== gate:helm-image-digests ==="

version="$(awk -F'"' '/^appVersion:/ {print $2}' "$CHART/Chart.yaml")"
tagged="$(render --set gateway.image.tag=)"
grep -q "image: \"vexaai/vexa-gateway:v$version\"" <<<"$tagged" || fail "the release tag path changed"
grep -q 'image: "vexaai/vexa-gateway:one"' <<<"$(render --set global.imageTag=one)" || fail "global.imageTag changed"
echo "  OK: empty digest preserves tag references"

pinned=(--set global.imageTag=)
for component in gateway adminApi meetingApi runtime agentApi terminal dashboard mcp signals credentialBroker flows crm; do
  pinned+=(--set "$component.image.tag=" --set "$component.image.digest=$DIGEST")
done
all=(--set dashboard.enabled=true --set migrations.enabled=true --set mcp.enabled=true --set signals.enabled=true
     --set credentialBroker.enabled=true --set flows.enabled=true --set crm.enabled=true --set crm.orgId=1)
out="$(render "${pinned[@]}" "${all[@]}")"
for image in vexaai/vexa-gateway vexaai/vexa-admin-api vexaai/vexa-meeting-api vexaai/vexa-runtime \
             vexaai/vexa-agent-api vexaai/vexa-terminal vexaai/dashboard vexaai/vexa-mcp vexaai/vexa-signals \
             vexaai/vexa-credential-broker vexaai/vexa-flows vexaai/vexa-crm; do
  grep -q "image: \"$image@$DIGEST\"" <<<"$out" || fail "$image is not pinned"
  if grep -q "$image:" <<<"$out"; then fail "$image is also rendered by tag"; fi
done
grep -A1 'name: AGENT_IMAGE$' <<<"$out" | grep -q "vexaai/vexa-agent-api@$DIGEST" || fail "the spawned agent image is not pinned"
echo "  OK: every component with image.digest renders repository@sha256"

one=(--set global.imageTag= --set gateway.image.tag=)
expect_render_failure "truncated digest" "${one[@]}" --set gateway.image.digest=sha256:abc
expect_render_failure "uppercase digest" "${one[@]}" --set gateway.image.digest="sha256:$(printf 'A%.0s' {1..64})"
expect_render_failure "wrong digest algorithm" "${one[@]}" --set gateway.image.digest="sha512:${DIGEST#sha256:}"
expect_render_failure "component digest plus component tag" --set global.imageTag= --set gateway.image.tag=v1 --set gateway.image.digest="$DIGEST"
expect_render_failure "component digest plus global tag" "${one[@]}" --set gateway.image.digest="$DIGEST" --set global.imageTag=mutable

echo "gate:helm-image-digests PASS"

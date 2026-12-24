#!/usr/bin/env bash
# `make probe SURFACE=helm` reaches the gateway, admin-api and the Secret by the names a default render gives them.
set -euo pipefail

HELM_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CHART="$HELM_DIR/charts/vexa"

if ! command -v helm >/dev/null 2>&1; then
  echo "SKIP: helm not installed"
  exit 0
fi

fail() { echo "FAIL: $*" >&2; exit 1; }

echo "=== gate:helm-probe-names ==="

# The probe's own lines that name what it reaches, run as written with the defaults for the release.
names="$(sed -n '/^NS=/,/^PF_PIDS=/p' "$HELM_DIR/probe.sh")"
probe_name() {  # probe_name <release> <variable>
  env -i PATH="$PATH" RELEASE="$1" bash -c "set -u; $names"$'\n'"echo \"\$$2\"" || fail "the probe sets no $2"
}
kind_named() {  # kind_named <render> <kind> <name>
  awk -v kind="$2" -v name="$3" '
    /^---/ { k = ""; inmeta = 0 }
    /^kind: / { k = $2 }
    /^metadata:/ { inmeta = 1; next }
    inmeta && /^  name: / { if (k == kind && $2 == name) found = 1; inmeta = 0 }
    END { exit !found }' <<<"$1"
}

# The default release name, and one long enough that the chart cuts its names to 63 characters.
for release in vexa "$(printf 'r%.0s' $(seq 1 50))"; do
  render="$(helm template "$release" "$CHART" -n vexa -f "$CHART/values-test.yaml")"
  gateway="$(probe_name "$release" GW_SVC)" admin="$(probe_name "$release" ADMIN_SVC)"
  kind_named "$render" Service "$gateway" || fail "the probe forwards svc/$gateway, which the chart does not make"
  kind_named "$render" Service "$admin" || fail "the probe forwards svc/$admin, which the chart does not make"
  secret="$(probe_name "$release" ADMIN_SECRET)"
  kind_named "$render" Secret "$secret" || fail "the probe reads its admin key from Secret $secret, which the chart does not make"
  echo "  OK: svc/$gateway, svc/$admin and Secret $secret are the chart's"
done

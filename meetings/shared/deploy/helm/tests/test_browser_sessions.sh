#!/usr/bin/env bash
# The sign-in browser: rendered reachable only while one can be opened, and then only from meeting-api.
set -euo pipefail

HELM_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CHART="$HELM_DIR/charts/vexa"

if ! command -v helm >/dev/null 2>&1; then
  echo "SKIP: helm not installed"
  exit 0
fi

fail() { echo "FAIL: $*" >&2; exit 1; }
# The release "vexa" in the namespace "vexa": every name is the chart's full name, vexa-vexa, and its component.
BS=vexa-vexa-bs
render() { helm template vexa "$CHART" -n vexa -f "$CHART/values-test.yaml" "$@"; }
# One document of a render, by kind and name.
doc() { awk -v want="$2" -v kind="$1" 'BEGIN{RS="\n---\n"} $0 ~ "\nkind: " kind "\n" && $0 ~ "\n  name: " want "\n" {print}' <<<"$3"; }

echo "=== gate:helm-browser-sessions ==="

for f in "--set features=" "--set features=calls" "--set features=all\\,-browser_bots" \
         "--set features=browser_bots --set credentialBroker.botAccounts=false" \
         "--set features=all --set runtime.backend=docker"; do
  # shellcheck disable=SC2086
  r="$(render $f)"
  if grep -qE 'vexa-bs|browser-sessions|RUNTIME_BROWSER_SESSION_SUBDOMAIN|VEXA_BOT_ACCOUNTS_WORKLOAD_HOST|6080' <<<"$r"; then
    fail "with $f the sign-in browser is reachable, but none can be opened"
  fi
done
echo "  OK: with browser_bots off, without bot accounts or without the Kubernetes runtime nothing is opened"

for f in "features=browser_bots" "features=all" "features=calls\,browser_bots" "features=-browser_bots\,all"; do
  on="$(render --set "$f")"

  svc="$(doc Service "$BS" "$on")"
  [ -n "$svc" ] || fail "$f: no headless Service $BS for the sign-in browser"
  grep -q '^  clusterIP: None$' <<<"$svc" || fail "$f: $BS is not headless"
  grep -q '^    runtime.subdomain: "'"$BS"'"$' <<<"$svc" || fail "$f: $BS does not select the runtime's sign-in Pods"
  grep -q '^    runtime.managed: "true"$' <<<"$svc" || fail "$f: $BS selects Pods the runtime did not start"
  grep -q 'port: 6080' <<<"$svc" || fail "$f: $BS does not publish 6080"

  runtime="$(doc Deployment vexa-vexa-runtime "$on")"
  meeting_api="$(doc Deployment vexa-vexa-meeting-api "$on")"
  [ -n "$runtime" ] && [ -n "$meeting_api" ] || fail "$f: no runtime or meeting-api Deployment in the render"
  grep -A1 'name: RUNTIME_BROWSER_SESSION_SUBDOMAIN' <<<"$runtime" | grep -q "value: \"$BS\"" \
    || fail "$f: the runtime does not put sign-in Pods under $BS"
  grep -A1 'name: VEXA_BOT_ACCOUNTS_WORKLOAD_HOST' <<<"$meeting_api" | grep -q "value: \"vexa-{workload_id}.$BS.vexa.svc.cluster.local\"" \
    || fail "$f: meeting-api does not look the sign-in browser up under $BS"
  [ "$(grep -c 'name: RUNTIME_BROWSER_SESSION_SUBDOMAIN\|name: VEXA_BOT_ACCOUNTS_WORKLOAD_HOST' <<<"$on")" = 2 ] \
    || fail "$f: the sign-in browser's settings reach a Pod other than the runtime and meeting-api"

  in="$(doc NetworkPolicy vexa-vexa-browser-sessions-ingress "$on")"
  [ -n "$in" ] || fail "$f: nothing lets meeting-api reach the sign-in browser"
  grep -q '^      runtime.subdomain: "'"$BS"'"$' <<<"$in" || fail "$f: the 6080 way in is open to Pods that are not sign-in browsers"
  [ "$(grep -c 'app.kubernetes.io/component:' <<<"$in")" = 1 ] || fail "$f: the 6080 way in admits more than one component"
  grep -q 'app.kubernetes.io/component: meeting-api' <<<"$in" || fail "$f: the 6080 way in is not from meeting-api"
  grep -q 'port: 6080' <<<"$in" || fail "$f: the way in is not on 6080"
  if grep -qE 'ipBlock|namespaceSelector|podSelector: \{\}' <<<"$in"; then fail "$f: the 6080 way in is wider than meeting-api"; fi

  out="$(doc NetworkPolicy vexa-vexa-browser-sessions-egress "$on")"
  [ -n "$out" ] || fail "$f: meeting-api may not connect to the sign-in browser"
  grep -q 'app.kubernetes.io/component: meeting-api' <<<"$out" || fail "$f: the 6080 way out is not meeting-api's"
  grep -q "runtime.subdomain: \"$BS\"" <<<"$out" || fail "$f: meeting-api's 6080 way out reaches Pods that are not sign-in browsers"
done
echo "  OK: with browser_bots on, sign-in Pods have a name under $BS and take meeting-api, and only it, on 6080"

grep -A1 'name: VEXA_BOT_ACCOUNTS_WORKLOAD_HOST' <<<"$(render --set features=browser_bots --set global.clusterDomain=corp.internal)" \
  | grep -q "value: \"vexa-{workload_id}.$BS.vexa.svc.corp.internal\"" || fail "meeting-api's address ignores global.clusterDomain"
echo "  OK: meeting-api's address carries the cluster domain"

nodeny="$(render --set features=browser_bots --set networkPolicy.defaultDeny.enabled=false)"
[ -z "$(doc NetworkPolicy vexa-vexa-browser-sessions-egress "$nodeny")" ] \
  || fail "without the namespace default an egress policy would close meeting-api to everything else"
[ -n "$(doc NetworkPolicy vexa-vexa-browser-sessions-ingress "$nodeny")" ] || fail "without the namespace default the 6080 way in is gone"
echo "  OK: without the namespace default meeting-api keeps its open egress"

[ -z "$(doc NetworkPolicy vexa-vexa-browser-sessions-ingress "$(render --set features=browser_bots --set networkPolicy.enabled=false)")" ] \
  || fail "with network policies off a policy is still rendered"
echo "  OK: with network policies off none is rendered"
echo "gate:helm-browser-sessions PASS"

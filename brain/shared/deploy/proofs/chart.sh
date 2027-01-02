#!/bin/bash
# Does the chart install a Brain, and bring it to a newer version and back while people use it?   Needs Docker, kind, kubectl, helm.
#
#   shared/deploy/proofs/chart.sh [<older tree of brain/>]     from the older tree to this one. Without it both are this tree under two labels
#   shared/deploy/proofs/chart.sh down <name>                  takes the cluster of that run and its images away. The run says its name first: brain-trial-chart-<mark>
#
#   1. install: new keys, the database, the API, `verify`
#   2. upgrade while somebody asks all the time: not one question is lost
#   3. a database that is newer than the image is refused
#   4. back to the version before, the same way
#
# The cluster is one container on this machine, held to 4 processors and 6 GB, with a PostgreSQL that is thrown away. It asks nothing of any other.
set -euo pipefail
cd "$(dirname "$0")/../../.."
boxes=shared/deploy/proofs/boxes
k() { kubectl --context "kind-$cluster" "$@"; }
h() { helm --kube-context "kind-$cluster" "$@"; }
say() { echo "chart: $*"; }
fail() { say "FAIL $*"; k get pods; exit 1; }
if [ "${1:-}" = down ]; then
  cluster=${2:?which one: the name it said first, brain-trial-chart-<mark>}
  "$boxes" left "$cluster"             # and no further with a name that is not of a run
  kind delete cluster --name "$cluster"
  "$boxes" clear "$cluster"
  exit
fi
older=${1:-.}
cluster=$("$boxes" new chart) image=$cluster
export KIND_EXPERIMENTAL_DOCKER_NETWORK=$cluster       # without it kind puts the cluster into the network `kind`, where everybody's clusters are
say "all of it is called $cluster, and stays until: chart.sh down $cluster"

say "a cluster, two images"
kind create cluster --name "$cluster" --wait 120s
docker update --cpus 4 --memory 6g --memory-swap 6g "$cluster-control-plane" >/dev/null
docker build -q --memory 2g -f "$older/shared/deploy/images/Dockerfile" --build-arg BRAIN_BUILD=older -t "$image:older" "$older"
docker build -q --memory 2g -f shared/deploy/images/Dockerfile --build-arg BRAIN_BUILD=newer -t "$image:newer" .
kind load docker-image "$image:older" "$image:newer" --name "$cluster"

say "PostgreSQL, and new keys. The password is made here and is on no command line"
password=$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')
k create secret generic brain-pg --from-file=password=<(printf %s "$password") >/dev/null
printf 'host=brain-pg dbname=brain user=postgres password=%s\n' "$password" \
  | docker run --rm -i --name "$cluster-keys" --network none --entrypoint /app/shared/deploy/run/new-keys "$image:newer" | k create -f - >/dev/null
k apply -f shared/deploy/proofs/postgres-local.yaml >/dev/null
k rollout status deploy/brain-pg --timeout=180s

# release <install|upgrade> <label>
release() {
  h "$1" brain shared/deploy/helm/charts/brain --set image.repository="$image" --set image.tag="$2" --set edge.enabled=false \
    --set api.origin=https://brain.example.test --set database.firstKeeperEmail=keeper@example.test --wait --timeout 5m >/dev/null
}
# all_well <label>: this version answers, and `verify` finds nothing wrong
all_well() {
  k exec deploy/brain-api -- python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8080/v1/health', timeout=5).read().decode())" | grep -q "$1" \
    || fail "the API is not the $1 one"
  k create job "verify-$1-$2" --from=cronjob/brain-verify >/dev/null
  k wait --for=condition=complete "job/verify-$1-$2" --timeout=120s >/dev/null || { k logs "job/verify-$1-$2"; fail "verify"; }
}
# somebody asks through the Service until told to stop, and counts what was lost
somebody_asks() {
  k run asking --image="$image:newer" --image-pull-policy=Never --restart=Never --command -- python -c '
import os, time, urllib.request
asked = lost = 0
while not os.path.exists("/tmp/stop"):
    asked += 1
    try: urllib.request.urlopen("http://brain-api:8080/v1/health", timeout=5).read()
    except OSError as why: lost += 1; print(why, flush=True)
    time.sleep(0.05)
print("asked %d, lost %d" % (asked, lost))
raise SystemExit(1 if lost or asked < 20 else 0)' >/dev/null
  k wait --for=condition=Ready pod/asking --timeout=60s >/dev/null
}
nothing_lost() {
  k exec asking -- touch /tmp/stop
  k wait --for=jsonpath='{.status.phase}'=Succeeded pod/asking --timeout=60s >/dev/null || { k logs asking; fail "questions were lost in $1"; }
  say "$1: $(k logs asking | tail -1)"
  k delete pod asking >/dev/null
}

say "1. install"
release install older || { k logs job/brain-database; fail "install"; }
all_well older 1

say "2. upgrade while somebody asks"
somebody_asks
release upgrade newer || { k logs job/brain-database; fail "upgrade"; }
nothing_lost "the upgrade"
all_well newer 1

say "3. a database newer than the image is refused"
in_database() { k exec -i deploy/brain-pg -- psql -U postgres -d brain -v ON_ERROR_STOP=1 -At "$@"; }
form() { in_database -q -v form=groups -v step="$1" -v files="$2" -v oldest_api="$3" < core/sql/create/upgrades/form.sql; }
IFS='|' read -r _ step files oldest < <(echo 'SELECT * FROM core_form()' | in_database)
form $((step + 1)) of-tomorrow "$oldest"
said=$(release upgrade newer 2>&1) && fail "it was taken"
k logs job/brain-database | grep "REFUSED" || fail "refused for another reason: $said"
form "$step" "$files" "$oldest"

say "4. back, while somebody asks"
somebody_asks
h rollback brain 1 --wait --timeout 5m >/dev/null || fail "rollback"
nothing_lost "the way back"
if [ "$older" = . ]; then all_well older 2; else say "the older verify is not asked: the database stays at the newer step"; fi
say "PASS. The cluster stays to be looked at: chart.sh down $cluster takes it away"

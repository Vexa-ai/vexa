#!/usr/bin/env bash
# remove-stack-bots.sh against a real Docker host: two stacks side by side, made here as plain
# containers and networks with the labels Docker Compose and the runtime put on theirs. Only the
# named stack's bots go; the other stack's bots, a container without the runtime's label, a bot on
# no stack's network and the stacks' own services stay.
#
#   bash meetings/runtime/tests/remove-stack-bots.test.sh
#
# IMAGE: a local image with `sleep` (default busybox:latest, never pulled). EXTRA_LABEL: one more
# label put on everything this test makes. PREFIX: the start of every name it makes.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
script="$here/../remove-stack-bots.sh"
image=${IMAGE:-busybox:latest}
prefix=${PREFIX:-remove-stack-bots-test}
mark="remove-stack-bots.test=$prefix"
labels=(--label "$mark")
[ -n "${EXTRA_LABEL:-}" ] && labels+=(--label "$EXTRA_LABEL")
root=$(mktemp -d)
failed=0

cleanup() {
  docker ps -aq --filter "label=$mark" | xargs -r docker rm -fv >/dev/null 2>&1 || true
  docker network ls -q --filter "label=$mark" | xargs -r docker network rm >/dev/null 2>&1 || true
  rm -rf "$root"
}
trap cleanup EXIT

stack() { # stack <a|b>: a compose project with one network and one service, made from $root/<a|b>/compose
  local s=$1
  mkdir -p "$root/$s/compose"
  docker network create "${labels[@]}" --label "com.docker.compose.project=$prefix-$s" \
    --label com.docker.compose.network=default "$prefix-${s}_default" >/dev/null
  docker run -d "${labels[@]}" --pull never --name "$prefix-$s-service" --network "$prefix-${s}_default" \
    --label "com.docker.compose.project=$prefix-$s" --label "com.docker.compose.project.working_dir=$root/$s/compose" \
    --label com.docker.compose.service=runtime "$image" sleep 600 >/dev/null
}
bot() { # bot <name> <network> <running|exited|created> [labels...]: a container as the runtime starts one
  local name=$1 net=$2 state=$3; shift 3
  if [ "$state" = created ]; then
    docker create "${labels[@]}" --pull never --name "$prefix-$name" --network "$net" "$@" "$image" sleep 600 >/dev/null
  elif [ "$state" = exited ]; then
    docker run -d "${labels[@]}" --pull never --name "$prefix-$name" --network "$net" "$@" "$image" true >/dev/null
  else
    docker run -d "${labels[@]}" --pull never --name "$prefix-$name" --network "$net" "$@" "$image" sleep 600 >/dev/null
  fi
}
managed() { echo --label runtime.managed=true --label "runtime.workload_id=$1"; }
left() { docker ps -a --filter "label=$mark" --format '{{.Names}}' | sed "s/^$prefix-//" | LC_ALL=C sort | tr '\n' ' '; }
check() { # check <what> <want> <got>
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1"; echo "     want: $2"; echo "     got:  $3"; failed=1; fi
}

stack a
stack b
bot a-bot-running "$prefix-a_default" running $(managed a1)
bot a-bot-exited "$prefix-a_default" exited $(managed a2)
bot a-bot-created "$prefix-a_default" created $(managed a3)
bot a-no-label "$prefix-a_default" exited
bot b-bot-running "$prefix-b_default" running $(managed b1)
bot b-bot-exited "$prefix-b_default" exited $(managed b2)
bot bridge-bot bridge exited $(managed x1)
docker wait "$prefix-a-bot-exited" "$prefix-b-bot-exited" "$prefix-a-no-label" "$prefix-bridge-bot" >/dev/null

all="a-bot-created a-bot-exited a-bot-running a-no-label a-service b-bot-exited b-bot-running b-service bridge-bot "
after_a="a-no-label a-service b-bot-exited b-bot-running b-service bridge-bot "

DESTROY= sh "$script" "$root/a/compose"
check "without DESTROY=yes nothing is removed" "$all" "$(left)"

DESTROY=yes sh "$script" "$root/a/compose"
check "only stack a's bots are removed, running and finished" "$after_a" "$(left)"

DESTROY=yes sh "$script" "$root/a/compose"
check "a second run with nothing left is no error and removes nothing" "$after_a" "$(left)"

DESTROY=yes sh "$script" "$root/none/compose"
check "a folder with no stack removes nothing" "$after_a" "$(left)"

docker stop "$prefix-b-service" >/dev/null
DESTROY=yes sh "$script" "$root/b/compose"
check "a stopped stack's bots are found too" "a-no-label a-service b-service bridge-bot " "$(left)"

exit $failed

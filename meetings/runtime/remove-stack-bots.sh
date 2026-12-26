#!/bin/sh
# Removes the meeting bots' containers of ONE Docker Compose stack of Vexa, before the stack itself is
# removed. A finished bot keeps its container, and in it the sound and words of its meeting, so a stack
# removed without them leaves those behind.
#
# Which containers, from Docker's own facts only, never by a name:
#   - the stack: the containers Docker Compose started from <compose folder>
#     (label com.docker.compose.project.working_dir), and the networks they are attached to that
#     belong to the same compose project (label com.docker.compose.project);
#   - its bots: containers the runtime started (label runtime.managed=true, no compose label) that
#     are attached to one of those networks, the runtime's own rule for telling its stack's containers
#     from another stack's on the same Docker host.
# Running bots are stopped first. Nothing else is touched: another stack's bots, containers without
# the runtime's label, the stack's own services, its networks and volumes.
#
#   DESTROY=yes remove-stack-bots.sh <compose folder>
#
# Without DESTROY=yes it removes nothing. With nothing to remove it is no error.
set -eu

say() { echo "remove-stack-bots: $*" >&2; }

dir=${1:?usage: DESTROY=yes remove-stack-bots.sh <compose folder>}
if [ "${DESTROY:-}" != "yes" ]; then
  say "nothing removed: DESTROY=yes is not set"
  exit 0
fi
if ! command -v docker >/dev/null 2>&1; then
  say "nothing removed: docker is not found"
  exit 0
fi

# Compose records the folder as it resolved it; ask for the path as given and as the real path.
real=$(cd "$dir" 2>/dev/null && pwd -P) || real=$dir

# The stack's networks: ids and names, each owned by the compose project of the stack's containers.
ids=" "
names=" "
for folder in "$dir" "$real"; do
  for c in $(docker ps -aq --filter "label=com.docker.compose.project.working_dir=$folder"); do
    project=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$c" 2>/dev/null) || continue
    [ -n "$project" ] || continue
    for n in $(docker inspect --format '{{range $name, $e := .NetworkSettings.Networks}}{{$e.NetworkID}} {{end}}' "$c" 2>/dev/null); do
      line=$(docker network inspect --format '{{.Id}} {{.Name}} {{index .Labels "com.docker.compose.project"}}' "$n" 2>/dev/null) || continue
      set -- $line
      [ "${3:-}" = "$project" ] || continue
      case "$ids" in *" $1 "*) ;; *) ids="$ids$1 "; names="$names$2 " ;; esac
    done
  done
done

if [ "$ids" = " " ]; then
  say "no container of the stack in $dir is left, so its bots cannot be told from another stack's; none removed"
  exit 0
fi

removed=0
for b in $(docker ps -aq --filter "label=runtime.managed=true"); do
  facts=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}|{{.HostConfig.NetworkMode}}|{{range $name, $e := .NetworkSettings.Networks}}{{$e.NetworkID}} {{end}}|{{.State.Running}}' "$b" 2>/dev/null) || continue
  compose=${facts%%|*}; rest=${facts#*|}
  mode=${rest%%|*}; rest=${rest#*|}
  attached=${rest%%|*}; running=${rest#*|}
  [ -z "$compose" ] || continue # a service of some stack, not a bot
  ours=no
  case "$ids$names" in *" $mode "*) ours=yes ;; esac
  for n in $attached; do
    case "$ids" in *" $n "*) ours=yes ;; esac
  done
  [ "$ours" = yes ] || continue
  if [ "$running" = true ]; then
    docker stop "$b" >/dev/null 2>&1 || true
  fi
  if docker rm -v "$b" >/dev/null 2>&1; then
    removed=$((removed + 1))
  elif docker inspect "$b" >/dev/null 2>&1; then
    say "could not remove bot container $b"
    exit 1
  fi
done
say "removed $removed bot container(s) of the stack in $dir"
